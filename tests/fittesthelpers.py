from fitbrowser import fitact
from fitbrowser import fitconfig
from fitbrowser import fithtml
from fitbrowser import fitapp
from .dummyactivities import *

def makeTestResourceGenerator():
    model = fitapp.Model(False)
    model.activities = DummyActivities()
    rg = fithtml.ResourceGenerator(model)
    assert len(model.activities) == 2
    assert len(model.groupedActivities) == 2
    return rg
