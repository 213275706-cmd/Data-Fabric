"""Source-side process. One JSON request over stdin, no arbitrary SQL or paths."""
import sys
import json
import math
import statistics
from datetime import timedelta
from pathlib import Path

# Compute on a curated daily series. No personal columns are projected.
DAILY="""
WITH normalized AS (
 SELECT row_id,business_id,diagnosis,
 replace(left(observed_at,10),'/','-') AS dt
 FROM public.visits
 WHERE business_id IS NOT NULL AND diagnosis IS NOT NULL
), ranked AS (
 SELECT *,row_number() OVER (PARTITION BY business_id ORDER BY row_id) AS rn
 FROM normalized
 WHERE dt ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
)
SELECT dt::date AS day,count(*) FILTER (WHERE diagnosis LIKE 'J%') AS total
FROM ranked WHERE rn=1 AND dt::date < (now() AT TIME ZONE 'Asia/Shanghai')::date
GROUP BY dt::date ORDER BY day DESC LIMIT 180
"""

def forecast(rows):
    # Fit a weekday seasonal mean and compare on a chronological holdout.
    if len(rows)<56 or (rows[-1][0]-rows[0][0]).days!=len(rows)-1:
        raise ValueError('series')
    def fit(data):
        return [statistics.mean(n for day,n in data if day.weekday()==w) for w in range(7)]
    train,test=rows[:-14],rows[-14:]
    means=fit(train)
    base=statistics.mean(n for day,n in train)
    mae=statistics.mean(abs(n-means[d.weekday()]) for d,n in test)
    reference=statistics.mean(abs(n-base) for d,n in test)
    result={'mae':round(mae,2),'baseline_mae':round(reference,2),'days':len(rows)}
    full=fit(rows) if mae<reference else [statistics.mean(n for _,n in rows)]*7
    for i in range(1,8):
        day=rows[-1][0]+timedelta(days=i)
        result['day'+str(i)]=round(full[day.weekday()],2)
    return result

def run(request):
    import psycopg
    if request!={'algorithm':'respiratory_week_v1'}:raise ValueError()
    config=json.loads(Path(__file__).with_name('node.json').read_text('utf8'))
    with psycopg.connect(**config,sslmode='verify-full',connect_timeout=5,
                         options='-c default_transaction_read_only=on -c statement_timeout=15000') as c:
        rows=c.execute('select day,total from city_products.respiratory_daily order by day').fetchall()
    if not rows or len(rows)>180:raise ValueError()
    return dict(forecast(rows),as_of=rows[-1][0].isoformat())

if __name__=='__main__':
    try:
        print(json.dumps(run(json.loads(sys.stdin.buffer.read(2048))),allow_nan=False))
    except Exception:
        sys.exit(2)
