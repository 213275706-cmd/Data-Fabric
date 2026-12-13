"""Fixed-horizon validation on daily aggregate series only."""
from datetime import date,timedelta
import numpy as np
from platform_core.storage import DomainError

def predict(rows,share=False):
    from sklearn.ensemble import RandomForestRegressor,GradientBoostingRegressor
    from sklearn.linear_model import Ridge
    ordered=sorted(rows,key=lambda r:r['day'])
    end=date.fromisoformat(ordered[-1]['day'])
    if len(rows)<56 or any(date.fromisoformat(r['day'])!=end-timedelta(days=i) for i,r in enumerate(reversed(ordered))):
        raise DomainError('预测需要至少 56 个连续观测日。请先修复断档。',409)
    values=np.array([r['target'] for r in ordered],dtype=float)
    def fit(y):
        x=np.lib.stride_tricks.sliding_window_view(y,8)
        methods={'七日均值':lambda v:np.mean(v[-7:]),'同期基线':lambda v:v[-7],
                 '指数平滑':lambda v:np.average(v,weights=.8**np.arange(len(v))[::-1])}
        for name,model in [('岭回归',Ridge()),('随机森林',RandomForestRegressor(n_estimators=40,min_samples_leaf=3,random_state=42)),
                           ('梯度提升',GradientBoostingRegressor(n_estimators=40,random_state=42))]:
            model.fit(x[:,:7],x[:,7])
            methods[name]=lambda v,m=model:m.predict([v[-7:]])[0]
        result={}
        for name,fn in methods.items():
            v=y.tolist()
            for i in range(7):v.append(float(np.clip(fn(v),0,100 if share else np.inf)))
            result[name]=np.array(v[-7:])
        return result
    errors={}
    for i in (14,7):
        for name,est in fit(values[:-i]).items():
            errors[name]=errors.get(name,0)+float(np.mean(np.abs(est-values[len(values)-i:len(values)-i+7])))/2
    best=min(errors,key=errors.get)
    future=fit(values)[best]
    if not np.isfinite(future).all():raise DomainError('模型输出无效',409)
    return dict(validation=[dict(model=k,mae=round(errors[k],4)) for k in sorted(errors,key=errors.get)],
                forecast=[dict(day=str(end+timedelta(days=i)),estimate=round(float(x),3)) for i,x in enumerate(future,1)])
