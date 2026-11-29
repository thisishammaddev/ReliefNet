
def jain_fairness(values):
    v=[float(x) for x in values]
    if not v or sum(v)==0: return 1.0
    n=len(v); num=sum(v)**2; den=n*sum(x*x for x in v)
    return round(num/den,4) if den else 1.0
def gini(values):
    v=sorted(float(x) for x in values)
    if not v or sum(v)==0: return 0.0
    n=len(v); cum=sum((i+1)*x for i,x in enumerate(v))
    return round((2*cum)/(n*sum(v)) - (n+1)/n,4)
