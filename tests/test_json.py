import json
from .dummyactivities import *
from .fittesthelpers import *

def checkJson(rg, url):
    json.loads(generate(rg, url))

def test_gmapikey():
    rg = makeTestResourceGenerator()
    testKey = "Just Testing"
    rg.model.config["googleMaps"]["enable"] = True
    rg.model.config["googleMaps"]["apiKey"] = testKey
    data = json.loads(generate(rg, "/gmapikey.json"))
    assert data["key"] == testKey

def test_ActivitiesOverview():
    rg = makeTestResourceGenerator()
    checkJson(rg, "/index.json")

def test_AnnualPages():
    rg = makeTestResourceGenerator()
    count = 0
    year = rg.model.activities.calendar.getFirstYear()
    while year is not None:
        count = count + 1
        checkJson(rg, f"/{year:04d}.json")
        year = rg.model.activities.calendar.getNextYear(year)
    assert count > 0

def test_ActivityRecords():
    rg = makeTestResourceGenerator()
    count = 0
    for activity in rg.model.activities:
        count = count + 1
        checkJson(rg, f"/activity/{activity.time().isoformat()}.json")
    assert count > 0
