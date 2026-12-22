import os, webbrowser
from pathlib import Path
from werkzeug.serving import make_server

if __name__ == '__main__':
    os.environ['YIDAN_DATA']=str(Path(__file__).resolve().parent/'instance')
    os.environ['YIDAN_CLASS']='1'
    os.environ['YIDAN_DEMO_PASSWORD']='DemoOnly2026'
    from app import app, one
    from showcase import seed
    with app.app_context():
        if not one('SELECT 1 FROM staff_user'):
            result=app.test_cli_runner().invoke(args=['demo'])
            if result.exit_code:
                raise RuntimeError(result.output) from result.exception
            seed()
    server=make_server('127.0.0.1',5000,app,threaded=True)
    print('Open http://127.0.0.1:5000   |   Ctrl+C to stop')
    webbrowser.open('http://127.0.0.1:5000')
    server.serve_forever()
