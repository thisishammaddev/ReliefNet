
from app.metrics import jain_fairness, gini
def test_fairness_equal_is_one():
    assert jain_fairness([0.5,0.5,0.5])==1.0
def test_fairness_unequal_less_than_one_and_gini():
    assert jain_fairness([1,0,0])<0.5; assert gini([0,0,1])>0
