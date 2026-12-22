from contextlib import contextmanager
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from secrets import compare_digest, randbelow, token_urlsafe
import json
import os
import sqlite3

import click
from flask import (Flask, abort, flash, g, redirect, render_template, request,
                   send_file, session, url_for)
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from PIL import Image
from werkzeug.security import check_password_hash, generate_password_hash

BASE = Path(__file__).resolve().parent
DATA = Path(os.environ.get('YIDAN_DATA', BASE / 'instance')).resolve()
DATA.mkdir(parents=True, exist_ok=True)
FILES = DATA / 'evidence'
FILES.mkdir(exist_ok=True)
secret = DATA / 'session.key'
if not secret.exists():
    try:
        with secret.open('x') as f:
            f.write(token_urlsafe(48))
    except FileExistsError:
        pass

app = Flask(__name__)
app.config.update(SECRET_KEY=os.environ.get('YIDAN_SECRET') or secret.read_text(),
                  MAX_CONTENT_LENGTH=11 * 1024 * 1024,
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                  RETENTION_DAYS=int(os.environ.get('YIDAN_RETENTION_DAYS', 30)))
PENDING = ('重点审核', '待审核')
STATUSES = ('重点审核', '待审核', '待补充', '申诉中', '已通过', '已驳回')
ROLES = {'admin': '系统管理员', 'manager': '活动管理员', 'reviewer': '审核员'}
Image.MAX_IMAGE_PIXELS = 24_000_000


def now():
    return datetime.now().replace(microsecond=0).isoformat(timespec='seconds')


def db():
    if 'db' not in g:
        g.db = sqlite3.connect(DATA / 'app.sqlite3', timeout=10, isolation_level=None)
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys=ON')
    return g.db


def rows(sql, *args):
    return db().execute(sql, args).fetchall()


def one(sql, *args):
    return db().execute(sql, args).fetchone()


def execute(sql, *args):
    return db().execute(sql, args)


@contextmanager
def transaction():
    conn = db()
    conn.execute('BEGIN IMMEDIATE')
    added_files = []
    try:
        yield added_files
        conn.commit()
    except BaseException:
        conn.rollback()
        for path in added_files:
            path.unlink(missing_ok=True)
        raise


@app.teardown_appcontext
def close_db(_):
    conn = g.pop('db', None)
    if conn is not None:
        conn.close()


with app.app_context():
    db().executescript((BASE / 'schema.sql').read_text(encoding='utf-8'))


@app.before_request
def prepare_request():
    if 'csrf' not in session:
        session['csrf'] = token_urlsafe(24)
    if request.method == 'POST' and not compare_digest(
        request.form.get('csrf', '').encode(), session['csrf'].encode()
    ):
        abort(400, '页面已过期，请刷新后重试。')
    g.user = one('SELECT * FROM staff_user WHERE id=? AND enabled=1', session.get('user_id'))


def staff(role):
    def decorate(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            if not g.user:
                return redirect(url_for('login'))
            if g.user['role'] != role:
                abort(403)
            return fn(*args, **kwargs)
        return wrapped
    return decorate


@app.template_filter()
def money(cents):
    return f'{Decimal(cents) / 100:.2f}'


def field(name, limit=100, required=True):
    value = request.form.get(name, '').strip()
    if len(value) > limit or (required and not value):
        raise ValueError(f'请检查字段 {name}（最多 {limit} 个字符）。')
    return value


def integer(value, low, high):
    if not value.isascii() or not value.isdigit() or len(value) > 10:
        raise ValueError('请输入规定范围内的整数。')
    number = int(value)
    if not low <= number <= high:
        raise ValueError(f'请输入 {low} 至 {high} 之间的数值。')
    return number


def cents(value):
    try:
        if len(value) > 15:
            raise ValueError
        n = Decimal(value)
        if not n.is_finite() or n < 0 or n > 99999999 or n.as_tuple().exponent < -2:
            raise ValueError
        return int(n * 100)
    except (InvalidOperation, ValueError):
        raise ValueError('金额须为非负数，最多保留两位小数。') from None


def order_number():
    number = ''.join(request.form.get('order_no', '').split())
    if not 1 <= len(number) <= 100:
        raise ValueError('请输入有效订单号。')
    return number


def digest(value):
    return sha256(value.encode()).hexdigest()


def activity(aid):
    item = one('SELECT * FROM activity WHERE id=?', aid)
    if item is None:
        abort(404)
    return item


def active(item):
    return not item['closed_at'] and item['start_at'] <= now() < item['end_at']


def assigned(aid):
    if not one('SELECT 1 FROM review_assignment WHERE activity_id=? AND reviewer_id=?',
               aid, g.user['id']):
        abort(403)


def owned(aid):
    item = activity(aid)
    if item['owner_id'] != g.user['id']:
        abort(403)
    return item


def render(view, **kwargs):
    return render_template(view + '.html', roles=ROLES, active=active,
                           classroom=os.environ.get("YIDAN_CLASS")=="1", statuses=STATUSES, **kwargs)


@app.get('/')
def home():
    activities = rows('SELECT * FROM activity ORDER BY id DESC')
    reviewer_activities = {r['activity_id'] for r in rows(
        'SELECT activity_id FROM review_assignment WHERE reviewer_id=?', g.user['id'])} if g.user else set()
    return render('home', activities=[a for a in activities if active(a)], staff_list=activities,
                  reviewer_activities=reviewer_activities)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        user = one('SELECT * FROM staff_user WHERE login_name=? AND enabled=1',
                   request.form.get('login_name', ''))
        password = request.form.get('password', '')
        if user and len(password) <= 128 and check_password_hash(user['password_hash'], password):
            session.clear()
            session.update(user_id=user['id'], csrf=token_urlsafe(24))
            return redirect(url_for('home'))
        flash('账号或密码错误。')
    return render('login')


@app.post('/logout')
def logout():
    session.clear()
    return redirect(url_for('home'))


@app.route('/accounts', methods=['GET', 'POST'])
@staff('admin')
def accounts():
    if request.method == 'POST':
        try:
            action = request.form.get('action')
            if action == 'toggle':
                uid = integer(field('id'), 1, 2147483647)
                if uid == g.user['id']:
                    raise ValueError('当前登录账号不能停用。')
                execute('UPDATE staff_user SET enabled=1-enabled WHERE id=?', uid)
            else:
                role = field('role')
                password = field('password', 128)
                if role not in ROLES or len(password) < 8:
                    raise ValueError('请选择角色，密码至少 8 位。')
                execute('INSERT INTO staff_user(login_name,password_hash,display_name,role) VALUES(?,?,?,?)',
                        field('login_name', 64), generate_password_hash(password), field('display_name'), role)
            flash('账号已更新。')
        except sqlite3.IntegrityError:
            flash('登录名已存在。')
        except ValueError as error:
            flash(str(error))
        return redirect(url_for('accounts'))
    return render('accounts', accounts=rows('SELECT * FROM staff_user ORDER BY id'))


def config_lines(name, parse_value):
    result = []
    for line in field(name, 4000).splitlines():
        label, separator, val = line.partition('|')
        if not separator or not label.strip() or len(label.strip()) > 100:
            raise ValueError('请按“名称|值”填写配置，每行一项。')
        result.append((label.strip(), parse_value(val.strip())))
    if len(result) > 30 or len({label for label, _ in result}) != len(result):
        raise ValueError('渠道或款式名称重复，或超过 30 项。')
    return result


def shop_type(value):
    if value not in ('自营', '第三方'):
        raise ValueError('店铺类型须为自营或第三方。')
    return value


def requested_time(name):
    return datetime.strptime(field(name), '%Y-%m-%dT%H:%M').isoformat()


@app.route('/manage', defaults={'aid': None}, methods=['GET', 'POST'])
@app.route('/manage/<int:aid>', methods=['GET', 'POST'])
@staff('manager')
def manage(aid):
    item = owned(aid) if aid is not None else None
    if request.method == 'POST':
        try:
            with transaction():
                item = owned(aid) if aid is not None else None
                action = request.form.get('action')
                if action == 'close' and item and active(item):
                    execute('UPDATE activity SET closed_at=? WHERE id=?', now(), aid)
                elif action == 'assign' and item:
                    selected = set(request.form.getlist('reviewers'))
                    available = {str(r['id']) for r in rows(
                        "SELECT id FROM staff_user WHERE role='reviewer' AND enabled=1")}
                    if not selected <= available:
                        raise ValueError('请选择有效的审核员。')
                    execute('DELETE FROM review_assignment WHERE activity_id=?', aid)
                    db().executemany('INSERT INTO review_assignment VALUES(?,?)',
                                     [(aid, int(uid)) for uid in sorted(selected)])
                elif action == 'save':
                    desc = field('description', 2000, False)
                    end = requested_time('end_at')
                    if item and (item['closed_at'] or now() >= item['start_at']):
                        if end[:16] == item['end_at'][:16]:
                            end = item['end_at']
                        if end < item['end_at'] or (item['closed_at'] and end != item['end_at']):
                            raise ValueError('活动开始后只允许延长结束时间，提前关闭的活动不能重开。')
                        if item['end_at'] <= now() and end != item['end_at']:
                            raise ValueError('活动已结束，不能重开。')
                        execute('UPDATE activity SET description=?,end_at=? WHERE id=?', desc, end, aid)
                    else:
                        start = requested_time('start_at')
                        if start >= end or end <= now() or (item and start < now()):
                            raise ValueError('开始时间须早于结束时间，编辑未开始活动时开始时间须在未来。')
                        name = field('name')
                        lower = integer(field('min_percent'), 0, 1000)
                        upper = integer(field('max_percent'), lower, 1000)
                        cap = integer(field('max_qty'), 1, 10000)
                        channels = config_lines('channels', shop_type)
                        variants = config_lines('variants', cents)
                        if not item:
                            aid = execute('INSERT INTO activity(owner_id,name,description,start_at,end_at,min_percent,max_percent,max_qty) VALUES(?,?,?,?,?,?,?,?)',
                                          g.user['id'], name, desc, start, end, lower, upper, cap).lastrowid
                        else:
                            execute('UPDATE activity SET name=?,description=?,start_at=?,end_at=?,min_percent=?,max_percent=?,max_qty=? WHERE id=?',
                                    name, desc, start, end, lower, upper, cap, aid)
                            execute('DELETE FROM channel WHERE activity_id=?', aid)
                            execute('DELETE FROM variant WHERE activity_id=?', aid)
                        db().executemany('INSERT INTO channel(activity_id,name,shop_type) VALUES(?,?,?)',
                                         [(aid, label, kind) for label, kind in channels])
                        db().executemany('INSERT INTO variant(activity_id,name,unit_price) VALUES(?,?,?)',
                                         [(aid, label, price) for label, price in variants])
                else:
                    raise ValueError('这项操作当前不可用。')
            flash('活动设置已保存。')
            return redirect(url_for('manage', aid=aid))
        except ValueError as error:
            flash(str(error))
    channels, variants = catalog(aid)
    return render('manage', item=item, channels=channels, variants=variants,
                  locked=bool(item and now() >= item['start_at']),
                  reviewers=rows("SELECT * FROM staff_user WHERE role='reviewer' AND enabled=1 ORDER BY id"),
                  selected={r['reviewer_id'] for r in rows(
                      'SELECT reviewer_id FROM review_assignment WHERE activity_id=?', aid)})


def catalog(aid):
    return (rows('SELECT * FROM channel WHERE activity_id=? ORDER BY id', aid),
            rows('SELECT * FROM variant WHERE activity_id=? ORDER BY id', aid))


def quantities(variants):
    output = [(v['id'], integer(request.form.get(f'qty_{v["id"]}', '0') or '0', 0, 10000),
               v['unit_price']) for v in variants]
    selected = [(vid, qty, price) for vid, qty, price in output if qty]
    if not selected:
        raise ValueError('至少填写一种商品的购买数量。')
    return selected


def save_lines(sid, lines):
    execute('DELETE FROM submission_line WHERE submission_id=?', sid)
    db().executemany('INSERT INTO submission_line VALUES(?,?,?)',
                     [(sid, vid, qty) for vid, qty, _ in lines])


def get_lines(sid):
    return rows('SELECT l.*,v.name,v.unit_price FROM submission_line l JOIN variant v ON v.id=l.variant_id WHERE submission_id=? ORDER BY variant_id', sid)


def upload(required):
    file = request.files.get('evidence')
    if not file or not file.filename:
        if required:
            raise ValueError('请选择订单凭证图片。')
        return None
    data = file.stream.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise ValueError('图片最多 10 MB。')
    try:
        with Image.open(BytesIO(data)) as picture:
            fmt = picture.format
            if fmt not in ('JPEG', 'PNG'):
                raise ValueError
            picture.verify()
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
        raise ValueError('请上传有效的 JPG 或 PNG 图片。') from None
    return data, 'image/jpeg' if fmt == 'JPEG' else 'image/png'


def save_upload(sid, proof, kind, paths, appeal_id=None):
    if proof is None:
        return
    data, mime = proof
    key = token_urlsafe(24)
    path = FILES / key
    paths.append(path)
    path.write_bytes(data)
    execute('INSERT INTO evidence_file(submission_id,appeal_id,kind,storage_key,mime_type,size_bytes,created_at) VALUES(?,?,?,?,?,?,?)',
            sid, appeal_id, kind, key, mime, len(data), now())


def rate_check():
    cutoff = (datetime.now() - timedelta(minutes=1)).isoformat(timespec='seconds')
    client = digest(request.remote_addr or 'unknown')
    with transaction():
        execute('DELETE FROM rate_limit WHERE created_at<?', cutoff)
        if one('SELECT count(*) n FROM rate_limit WHERE client_key=?', client)['n'] >= 15:
            raise ValueError('提交太频繁，请一分钟后再试。')
        execute('INSERT INTO rate_limit VALUES(?,?)', client, now())


@app.route('/a/<int:aid>', methods=['GET', 'POST'])
def submit(aid):
    item = activity(aid)
    channels, variants = catalog(aid)
    if request.method == 'POST':
        try:
            rate_check()
            expected_answer = session.pop('answer', None)
            if expected_answer is None or request.form.get('captcha', '').strip() != str(expected_answer):
                raise ValueError('验证码错误，请重新计算。')
            proof = upload(True)
            order = order_number()
            channel = integer(field('channel_id'), 1, 2147483647)
            paid = cents(field('paid'))
            name = field('weibo_name', 100, False)
            token = token_urlsafe(18)
            with transaction() as paths:
                item = activity(aid)
                if not active(item):
                    raise ValueError('当前不在晒单时间内。')
                if not one('SELECT 1 FROM channel WHERE id=? AND activity_id=?', channel, aid):
                    raise ValueError('请选择该活动的购买渠道。')
                lines = quantities(catalog(aid)[1])
                expected = sum(qty * price for _, qty, price in lines)
                flags = []
                if not expected * item['min_percent'] <= paid * 100 <= expected * item['max_percent']:
                    flags.append('金额不一致')
                if sum(qty for _, qty, _ in lines) > item['max_qty']:
                    flags.append('件数异常')
                status = '重点审核' if flags else '待审核'
                sid = execute('INSERT INTO submission(activity_id,channel_id,order_no,expected_amount,paid_amount,weibo_name,submitted_at,status,anomaly_codes,access_hash) VALUES(?,?,?,?,?,?,?,?,?,?)',
                              aid, channel, order, expected, paid, name, now(), status, '、'.join(flags), digest(token)).lastrowid
                save_lines(sid, lines)
                save_upload(sid, proof, '原始', paths)
            return render('receipt', item=item, token=token, status=status, order=order)
        except sqlite3.IntegrityError as error:
            if 'submission.activity_id, submission.channel_id, submission.order_no' not in str(error):
                raise
            flash('该订单已晒单。')
        except ValueError as error:
            flash(str(error))
    x, y = randbelow(9) + 1, randbelow(9) + 1
    session['answer'] = x + y
    return render('submit', item=item, channels=channels, variants=variants, question=f'{x} + {y}')


def submission(aid, sid):
    record = one('SELECT s.*,c.name AS channel FROM submission s JOIN channel c ON c.id=s.channel_id WHERE s.activity_id=? AND s.id=?', aid, sid)
    if not record:
        abort(404)
    return record


@app.route('/a/<int:aid>/status', methods=['GET', 'POST'])
def status(aid):
    item = activity(aid)
    record = None
    can_appeal = False
    opinion = None
    if request.method == 'POST':
        try:
            rate_check()
            channel = integer(field('channel_id'), 1, 2147483647)
            record = one('SELECT * FROM submission WHERE activity_id=? AND channel_id=? AND order_no=?',
                         aid, channel, order_number())
            if not record:
                raise ValueError('没有找到对应的晒单。')
            proof = request.form.get('access', '')
            if proof and len(proof) <= 80 and compare_digest(record['access_hash'], digest(proof)):
                latest = one('SELECT opinion FROM review_record WHERE submission_id=? ORDER BY id DESC', record['id'])
                opinion = latest['opinion'] if latest else None
            can_appeal = record['status'] == '已驳回' and not one(
                'SELECT 1 FROM appeal WHERE submission_id=?', record['id'])
        except ValueError as error:
            flash(str(error))
    return render('status', item=item, channels=catalog(aid)[0], record=record, can_appeal=can_appeal, opinion=opinion)


@app.post('/a/<int:aid>/status/<int:sid>')
def follow_up(aid, sid):
    try:
        rate_check()
        action = request.form.get('action')
        with transaction() as paths:
            item = submission(aid, sid)
            if not compare_digest(item['access_hash'], digest(field('access', 80))):
                raise ValueError('修改凭证不正确。')
            if action == 'supplement' and item['status'] == '待补充':
                save_upload(sid, upload(True), '补充', paths)
                target = '待审核'
            elif action == 'appeal' and item['status'] == '已驳回' and not one(
                    'SELECT 1 FROM appeal WHERE submission_id=?', sid):
                original = one("SELECT id FROM review_record WHERE submission_id=? AND result='驳回' ORDER BY id DESC", sid)
                appeal_id = execute('INSERT INTO appeal(submission_id,original_review_id,reason,submitted_at) VALUES(?,?,?,?)',
                                    sid, original['id'], field('reason', 1000), now()).lastrowid
                save_upload(sid, upload(False), '申诉', paths, appeal_id)
                target = '申诉中'
            else:
                raise ValueError('当前状态不允许此操作。')
            execute('UPDATE submission SET status=?,version=version+1 WHERE id=?', target, sid)
        flash('材料已提交，当前状态：' + target)
    except ValueError as error:
        flash(str(error))
    return redirect(url_for('status', aid=aid))


@app.get('/review/<int:aid>')
@staff('reviewer')
def queue(aid):
    assigned(aid)
    items = rows("""SELECT s.*,a.submitted_at AS appeal_time FROM submission s
                 LEFT JOIN appeal a ON a.submission_id=s.id
                 WHERE s.activity_id=? AND s.status IN ('重点审核','待审核','申诉中')
                 ORDER BY CASE s.status WHEN '重点审核' THEN 0 WHEN '待审核' THEN 1 ELSE 2 END,
                 COALESCE(a.submitted_at,s.submitted_at),s.id""", aid)
    return render('queue', item=activity(aid), items=items)


@app.route('/review/<int:aid>/<int:sid>', methods=['GET', 'POST'])
@staff('reviewer')
def review(aid, sid):
    assigned(aid)
    record = submission(aid, sid)
    variants = catalog(aid)[1]
    if request.method == 'POST':
        try:
            with transaction():
                assigned(aid)
                record = submission(aid, sid)
                version = integer(field('version'), 0, 2147483647)
                if record['version'] != version:
                    raise ValueError('另一项操作已更新这条晒单，请重新查看。')
                result = field('result')
                opinion = field('opinion', 1000, result != '通过')
                before = after = None
                if record['status'] in PENDING and result in ('通过', '驳回', '要求补充'):
                    target = {'通过': '已通过', '驳回': '已驳回', '要求补充': '待补充'}[result]
                    if result == '通过':
                        lines = quantities(variants)
                        paid = cents(field('paid'))
                        before = json.dumps({'paid': record['paid_amount'], 'lines': [
                            [r['variant_id'], r['quantity']] for r in get_lines(sid)]})
                        after = json.dumps({'paid': paid, 'lines': [[v, q] for v, q, _ in lines]})
                        save_lines(sid, lines)
                        execute('UPDATE submission SET paid_amount=?,expected_amount=? WHERE id=?',
                                paid, sum(q*p for _, q, p in lines), sid)
                elif record['status'] == '申诉中' and result in ('改判通过', '维持驳回'):
                    appeal = get_appeal(sid)
                    if not appeal or appeal['result'] != '待处理' or appeal['original_reviewer'] == g.user['id']:
                        raise ValueError('请由其他已分配的审核员复核。')
                    target = '已通过' if result == '改判通过' else '已驳回'
                    execute('UPDATE appeal SET result=?,resolver_id=?,resolved_at=?,opinion=? WHERE id=?',
                            result, g.user['id'], now(), opinion, appeal['id'])
                else:
                    raise ValueError('当前状态不允许此次审核。')
                execute('UPDATE submission SET status=?,version=version+1 WHERE id=?', target, sid)
                execute('INSERT INTO review_record(submission_id,reviewer_id,reviewed_at,result,opinion,before_values,after_values) VALUES(?,?,?,?,?,?,?)',
                        sid, g.user['id'], now(), result, opinion, before, after)
            flash('审核已保存。')
            return redirect(url_for('queue', aid=aid))
        except ValueError as error:
            flash(str(error))
    return render('review', record=record, item=activity(aid), variants=variants,
                  counts={r['variant_id']: r['quantity'] for r in get_lines(sid)},
                  evidence=rows('SELECT * FROM evidence_file WHERE submission_id=? ORDER BY id DESC', sid),
                  history=rows('SELECT r.*,u.display_name FROM review_record r JOIN staff_user u ON u.id=r.reviewer_id WHERE submission_id=? ORDER BY r.id DESC', sid),
                  appeal=get_appeal(sid), pending=PENDING)


def get_appeal(sid):
    return one('SELECT a.*,r.reviewer_id AS original_reviewer,r.opinion AS original_opinion FROM appeal a JOIN review_record r ON r.id=a.original_review_id WHERE a.submission_id=?', sid)


@app.get('/evidence/<int:fid>')
@staff('reviewer')
def evidence(fid):
    file = one('SELECT f.*,s.activity_id FROM evidence_file f JOIN submission s ON s.id=f.submission_id WHERE f.id=?', fid)
    if not file:
        abort(404)
    assigned(file['activity_id'])
    path = FILES / file['storage_key']
    if file['deleted_at'] or not path.is_file():
        abort(404)
    response = send_file(path, mimetype=file['mime_type'], max_age=0)
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


def allocation(total, lines):
    weights = [r['quantity'] * r['unit_price'] for r in lines]
    if not sum(weights):
        weights = [r['quantity'] for r in lines]
    denominator = sum(weights)
    if not denominator:
        return []
    parts = [divmod(total * weight, denominator) for weight in weights]
    amounts = [base for base, _ in parts]
    ranking = sorted(range(len(lines)), key=lambda i: (-parts[i][1], lines[i]['variant_id']))
    for i in ranking[:total - sum(amounts)]:
        amounts[i] += 1
    return amounts


def masked(order):
    return '****' + (order[-4:] if len(order) > 4 else '')


@app.get('/report/<int:aid>')
@staff('manager')
def report(aid):
    item = owned(aid)
    filters = {key: request.args.get(key, '') for key in ('channel', 'from', 'to', 'group')}
    group = filters['group']
    if group not in ('variant', 'channel', 'hour', 'day'):
        group = 'variant'
    clause = ['s.activity_id=?']
    args = [aid]
    if filters['channel']:
        clause.append('s.channel_id=?')
        args.append(filters['channel'])
    for key, operator in (('from', '>='), ('to', '<=')):
        if filters[key]:
            try:
                val = datetime.strptime(filters[key], '%Y-%m-%dT%H:%M').isoformat()
            except ValueError:
                abort(400, '时间筛选格式有误。')
            if key == 'to':
                val = val[:-2] + '59'
            clause.append('s.submitted_at' + operator + '?')
            args.append(val)
    if filters['from'] and filters['to'] and filters['from'] > filters['to']:
        abort(400, '结束时间不能早于开始时间。')
    conn = db()
    conn.execute('BEGIN')
    try:
        records = rows('SELECT s.*,c.name AS channel FROM submission s JOIN channel c ON c.id=s.channel_id WHERE '
                       + ' AND '.join(clause) + ' ORDER BY s.submitted_at,s.id', *args)
        counts = {k: 0 for k in STATUSES}
        groups = {}
        detail = []
        orders = pieces = total = 0
        for record in records:
            counts[record['status']] += 1
            if record['status'] != '已通过':
                continue
            orders += 1
            total += record['paid_amount']
            lines = get_lines(record['id'])
            quantity = sum(line['quantity'] for line in lines)
            pieces += quantity
            if group == 'variant':
                for line, amount in zip(lines, allocation(record['paid_amount'], lines)):
                    values = groups.setdefault(line['name'], [0, 0, 0])
                    values[0] += 1
                    values[1] += line['quantity']
                    values[2] += amount
            else:
                label = record['channel'] if group == 'channel' else record['submitted_at'][:13 if group == 'hour' else 10].replace('T', ' ')
                values = groups.setdefault(label, [0, 0, 0])
                values[0] += 1
                values[1] += quantity
                values[2] += record['paid_amount']
            detail.append([masked(record['order_no']), record['channel'], record['submitted_at'].replace('T', ' '),
                           '、'.join(f'{r["name"]} × {r["quantity"]}' for r in lines), quantity, record['paid_amount']])
    finally:
        conn.rollback()
    if request.args.get('export') == '1':
        return excel(orders, pieces, total, groups, detail, counts, group)
    peak = max((v[1] for v in groups.values()), default=1)
    from collections import Counter
    daily = Counter(r[2][:10] for r in detail)
    trend = []
    if daily:
        first, last = [datetime.fromisoformat(x) for x in (min(daily),max(daily))]
        step = max(1, ((last-first).days+30)//30)
        for offset in range(0,(last-first).days+1,step):
            left = first + timedelta(days=offset)
            right = min(last,left + timedelta(days=step-1))
            label = str(left.date()) + (' 至 '+str(right.date()) if right>left else '')
            trend.append([label,sum(n for date,n in daily.items() if str(left.date())<=date<=str(right.date()))])
    return render('report', trend=trend, split=Counter(r[1] for r in detail).most_common(), item=item, peak=peak, counts=counts, groups=groups, detail=detail,
                  orders=orders, pieces=pieces, total=total, filters=filters,
                  group=group, channels=catalog(aid)[0])


def excel(orders, pieces, total, groups, detail, counts, group):
    book = Workbook(write_only=True)

    def add(sheet, values):
        cells = []
        for value in values:
            cell = WriteOnlyCell(sheet, value=value)
            if isinstance(value, str):
                cell.data_type = 's'
            elif isinstance(value, Decimal):
                cell.number_format = '0.00'
            cells.append(cell)
        sheet.append(cells)

    summary = book.create_sheet('汇总')
    add(summary, ['有效订单数', '购买件数', '审核确认实付金额（元）'])
    add(summary, [orders, pieces, Decimal(total) / 100])
    grouped = book.create_sheet('分组统计')
    add(grouped, ['分组', '订单数', '件数', '款式金额为分摊实付（元）' if group == 'variant' else '实付金额（元）'])
    for label, (num, qty, amount) in groups.items():
        add(grouped, [label, num, qty, Decimal(amount) / 100])
    sheet = book.create_sheet('已通过明细')
    add(sheet, ['脱敏订单号', '渠道', '提交时间', '款式明细', '件数', '实付金额（元）'])
    for record in detail:
        add(sheet, record[:-1] + [Decimal(record[-1]) / 100])
    progress = book.create_sheet('审核进度')
    add(progress, ['状态', '订单数'])
    for name, count in counts.items():
        add(progress, [name, count])
    out = BytesIO()
    book.save(out)
    out.seek(0)
    return send_file(out, as_attachment=True, download_name='一单一计_统计.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@app.cli.command('create-admin')
@click.argument('name')
@click.password_option()
def create_admin(name, password):
    """Create a system administrator."""
    if not name.strip() or len(password) < 8:
        raise click.ClickException('请填写账号名称，密码至少 8 位。')
    try:
        execute("INSERT INTO staff_user(login_name,password_hash,display_name,role) VALUES(?,?,?,'admin')",
                name, generate_password_hash(password), name)
    except sqlite3.IntegrityError:
        raise click.ClickException('账号名称已存在。') from None
    click.echo('管理员已创建。')


@app.cli.command('demo')
def demo():
    """Insert sample accounts and one classroom activity."""
    with transaction():
        if one('SELECT id FROM staff_user LIMIT 1'):
            raise click.ClickException('演示初始化需要空数据库。已有数据未改动。')
        users = {}
        demo_password = os.environ.get('YIDAN_DEMO_PASSWORD') or token_urlsafe(12)
        for login_name, display_name, role in (
            ('admin', '演示系统管理员', 'admin'), ('manager', '演示活动管理员', 'manager'),
            ('reviewer1', '演示审核员甲', 'reviewer'), ('reviewer2', '演示审核员乙', 'reviewer')
        ):
            users[login_name] = execute('INSERT INTO staff_user(login_name,password_hash,display_name,role) VALUES(?,?,?,?)',
                                        login_name, generate_password_hash(demo_password), display_name, role).lastrowid
        end = (datetime.now() + timedelta(days=30)).isoformat(timespec='seconds')
        aid = execute("""INSERT INTO activity(owner_id,name,description,start_at,end_at,min_percent,max_percent,max_qty)
                      VALUES(?,?,?,?,?,100,100,5)""", users['manager'], '保温杯晒单演示',
                      '课堂演示活动。请上传虚构订单凭证。', now(), end).lastrowid
        execute("INSERT INTO channel(activity_id,name,shop_type) VALUES(?,'品牌旗舰店','第三方')", aid)
        execute("INSERT INTO channel(activity_id,name,shop_type) VALUES(?,'活动自营店','自营')", aid)
        execute("INSERT INTO variant(activity_id,name,unit_price) VALUES(?,'天使杯',6980)", aid)
        execute("INSERT INTO variant(activity_id,name,unit_price) VALUES(?,'汪汪杯',6680)", aid)
        for login_name in ('reviewer1', 'reviewer2'):
            execute('INSERT INTO review_assignment VALUES(?,?)', aid, users[login_name])
    click.echo('账号：admin / manager / reviewer1 / reviewer2')
    click.echo('本地演示密码：' + demo_password)


@app.cli.command('cleanup')
def cleanup():
    """Remove expired evidence when there is no pending review or follow-up."""
    cutoff = (datetime.now() - timedelta(days=app.config['RETENTION_DAYS'])).isoformat(timespec='seconds')
    removed = failed = 0
    with transaction():
        eligible = rows("""SELECT f.* FROM evidence_file f
                         JOIN submission s ON s.id=f.submission_id JOIN activity a ON a.id=s.activity_id
                         WHERE f.deleted_at IS NULL AND COALESCE(a.closed_at,a.end_at)<=?
                         AND s.status IN ('已通过','已驳回')""", cutoff)
        for file in eligible:
            try:
                (FILES / file['storage_key']).unlink(missing_ok=True)
            except OSError:
                failed += 1
                continue
            execute('UPDATE evidence_file SET deleted_at=? WHERE id=?', now(), file['id'])
            removed += 1
    click.echo(f'清理 {removed} 张，失败 {failed} 张。')
    if failed:
        raise click.ClickException('可在下次计划任务重试。')


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
def error_page(error):
    messages = {403: '当前账号无权执行这个操作。', 404: '找不到这个页面或凭证。', 413: '上传文件过大。'}
    return render('error', message=messages.get(error.code, error.description)), error.code


if __name__ == '__main__':
    app.run(host='127.0.0.1', port=int(os.environ.get('YIDAN_PORT', 5000)))
