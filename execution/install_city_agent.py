"""Run on the city database host with the city_lab Python environment."""
import json
import secrets
import shutil
import sys
from pathlib import Path
from psycopg import sql
from source_agent import DAILY

def install():
    lab=Path(sys.argv[1]).resolve()
    sys.path.insert(0,str(lab))
    from pg_sync import connect,secret
    directory=secret/'node'
    directory.mkdir(exist_ok=True)
    path=directory/'node.json'
    password=json.loads(path.read_text())['password'] if path.exists() else secrets.token_hex(24)
    with connect('postgres') as db, db.transaction():
        if not path.exists():
            db.execute(sql.SQL('CREATE ROLE city_model LOGIN PASSWORD {}').format(sql.Literal(password)))
        db.execute('GRANT CONNECT ON DATABASE city_health TO city_model')
        db.execute('CREATE SCHEMA IF NOT EXISTS city_products')
        db.execute('CREATE OR REPLACE VIEW city_products.respiratory_daily WITH (security_barrier=true) AS '+DAILY)
        db.execute('GRANT USAGE ON SCHEMA city_products TO city_model')
        db.execute('GRANT SELECT ON city_products.respiratory_daily TO city_model')
    path.write_text(json.dumps(dict(host='127.0.0.1',port=5432,dbname='city_health',user='city_model',password=password)))
    shutil.copyfile(Path(__file__).with_name('source_agent.py'),directory/'agent.py')
    print('Agent installed')
if __name__=='__main__':install()
