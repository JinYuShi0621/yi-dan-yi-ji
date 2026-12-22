"""Synthetic classroom dataset. Used only by the local launcher on first run."""
from datetime import datetime, timedelta
from io import BytesIO
from random import Random
from secrets import token_urlsafe
from PIL import Image, ImageDraw, ImageFont

def receipt(order, a, b, paid):
    im = Image.new('RGB', (680, 480), '#eef3ff')
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((24,24,656,456),24,'white')
    def line(x,y,s,size=26,color='#1c3050'):
        d.text((x,y),s,font=ImageFont.load_default(size=size),fill=color)
    line(60,55,'DEMO    /    ORDER RECEIPT',30,'#385de3')
    line(60,116,order)
    for y in [170,330]:
        d.line((60,y,620,y),'#ccd5e4',2)
    for i,(title,qty,price) in enumerate([('01   Angel',a,'69.80'),('02   Puppy',b,'66.80')]):
        line(60,196+i*64,title)
        line(395,196+i*64,f'{qty}    x    {price}')
    line(60,367,'PAID    CNY')
    line(395,357,f'{paid/100:.2f}',42,'#2857db')
    buf=BytesIO()
    im.save(buf,'PNG')
    return buf.getvalue(), 'image/png'

def seed():
    from app import transaction,one,execute,save_lines,save_upload,digest
    rng=Random(25)
    today=datetime.now().replace(microsecond=0, second=0)
    def stamp(t):
        return t.isoformat()
    with transaction() as paths:
        if one("SELECT 1 FROM submission LIMIT 1") or one("SELECT count(*) n FROM activity")['n']!=1:
            return
        owner=one("SELECT id FROM staff_user WHERE login_name='manager'")['id']
        reviewer=one("SELECT id FROM staff_user WHERE login_name='reviewer1'")['id']
        aid=execute("""INSERT INTO activity(owner_id,name,description,start_at,end_at,min_percent,max_percent,max_qty)
        VALUES(?,?,?,?,?,100,100,5)""",owner,'冬日暖饮计划','模拟数据 · 体验多渠道审核与趋势分析。',stamp(today-timedelta(days=14)),stamp(today+timedelta(days=30))).lastrowid
        execute("INSERT INTO review_assignment SELECT ?,id FROM staff_user WHERE role='reviewer'",aid)
        channels=[execute("INSERT INTO channel(activity_id,name,shop_type) VALUES(?,?,?)",aid,n,t).lastrowid for n,t in [('品牌旗舰店','第三方'),('活动自营店','自营'),('品牌小程序','自营')]]
        v,w=[execute("INSERT INTO variant(activity_id,name,unit_price) VALUES(?,?,?)",aid,n,p).lastrowid for n,p in [('天使杯',6980),('汪汪杯',6680)]]
        i=0
        for day,num in enumerate([5,9,7,13,10,16,12,8,14,19,15,23,18,26]):
            for j in range(num):
                i+=1
                t=today-timedelta(days=14-day)+timedelta(minutes=40*j)
                a,b=rng.choice([(1,0),(1,1),(2,0),(0,1),(0,1),(2,1)])
                expected=a*6980+b*6680
                state='已通过'
                if day==13 and j>=10:
                    state=['已驳回']*2+['待补充']*3+['重点审核']*4+['待审核']*7
                    state=state[j-10]
                flag=state=='重点审核'
                paid=expected-1000 if flag else expected
                order=f'MOCK{100000+i}'
                sid=execute("""INSERT INTO submission(activity_id,channel_id,order_no,expected_amount,paid_amount,submitted_at,status,anomaly_codes,access_hash)
                VALUES(?,?,?,?,?,?,?,?,?)""",aid,rng.choice(channels+channels[:1]),order,expected,paid,stamp(t),state,'金额不一致' if flag else '',digest(token_urlsafe(18))).lastrowid
                save_lines(sid,[line for line in [(v,a,6980),(w,b,6680)] if line[1]])
                if state!='已通过':
                    save_upload(sid,receipt(order,a,b,expected),'原始',paths)
                    execute("UPDATE evidence_file SET created_at=? WHERE submission_id=?",stamp(t),sid)
                if state in ['已通过','已驳回','待补充']:
                    result={'已通过':'通过','已驳回':'驳回','待补充':'要求补充'}[state]
                    execute("INSERT INTO review_record(submission_id,reviewer_id,reviewed_at,result,opinion) VALUES(?,?,?,?,?)",sid,reviewer,stamp(t+timedelta(minutes=4)),result,'模拟记录')
