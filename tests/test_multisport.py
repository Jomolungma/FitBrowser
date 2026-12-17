import io
from datetime import datetime, timedelta, timezone

import pytest

from fitbrowser import fitact
from fitbrowser.fitact import fitactivity

START = datetime(2026, 7, 5, 8, 0, 0, tzinfo=timezone.utc)

# (sport, minutes after START, elapsed minutes, distance in meters) of each
# session of a synthetic triathlon FIT file, transitions included.
TRIATHLON = [
    ('swimming', 0, 30, 1500.0),
    ('transition', 30, 2, 100.0),
    ('cycling', 32, 60, 30000.0),
    ('transition', 92, 1, 50.0),
    ('running', 93, 30, 5000.0),
]


def semicircles(degrees):
    return round(degrees / fitactivity.SEMICIRCLE_TO_DEGREE)


def makeFitMessages(sessions):
    """FIT messages (as garmin_fit_sdk decodes them) for one activity with
    the given sessions: a record every 10 seconds through all of them, its
    distance starting at 0 again in each session (as Garmin devices do).
    """
    session_mesgs = []
    record_mesgs = []
    for index, (sport, offset_min, elapsed_min, distance_m) in enumerate(sessions):
        start = START + timedelta(minutes=offset_min)
        elapsed_s = elapsed_min * 60
        session_mesgs.append({
            'timestamp': start + timedelta(seconds=elapsed_s),
            'start_time': start,
            'sport': sport,
            'total_elapsed_time': float(elapsed_s),
            'total_timer_time': float(elapsed_s),
            'total_distance': distance_m,
        })
        steps = elapsed_s // 10
        for step in range(steps):
            record_mesgs.append({
                'timestamp': start + timedelta(seconds=step * 10),
                'position_lat': semicircles(48.0 + index * 0.1 + step * 1e-5),
                'position_long': semicircles(11.0 + step * 1e-5),
                'distance': distance_m * step / steps,
                'heart_rate': 120 + index,
            })
    return {'session_mesgs': session_mesgs, 'record_mesgs': record_mesgs, 'event_mesgs': []}


@pytest.fixture
def fakeFitDecoder(monkeypatch):
    """Makes FitActivity(io.BytesIO()) load the messages put into the
    returned list's first element, instead of decoding a real FIT file.
    """
    holder = []
    monkeypatch.setattr(fitactivity.Stream, 'from_buffered_reader', staticmethod(lambda source: None))
    monkeypatch.setattr(fitact.FitActivity, '_decode_fit', classmethod(lambda cls, stream: holder[0]))
    return holder


def test_FitTriathlonIsSplitIntoLegs(fakeFitDecoder):
    fakeFitDecoder.append(makeFitMessages(TRIATHLON))
    loaded = []
    activities = fitact.FitActivity(io.BytesIO(), name='triathlon.fit', callback=loaded.append)

    assert len(activities) == 3
    assert len(loaded) == 3
    summaries = [activity.summary() for activity in activities]
    assert [s['sport'] for s in summaries] == ['swimming', 'cycling', 'running']
    assert [s['timestamp'] for s in summaries] == [
        START, START + timedelta(minutes=32), START + timedelta(minutes=93)]
    assert [s['distance_m'] for s in summaries] == [1500.0, 30000.0, 5000.0]
    assert [s['duration_s'] for s in summaries] == [1800.0, 3600.0, 1800.0]
    assert summaries[1]['start_lat'] == pytest.approx(48.2, abs=1e-6)

    for index, (activity, expected) in enumerate(zip(activities, [1500.0, 30000.0, 5000.0])):
        records = activity.records()
        times = [datetime.fromisoformat(r['time']) for r in records]
        start = activity.time()
        # only the leg's own records, none of the transitions'
        assert all(start <= t <= start + timedelta(seconds=summaries[index]['duration_s']) for t in times)
        assert records[0]['distance_m'] == 0
        assert records[-1]['distance_m'] == pytest.approx(expected)
        assert all(r['heart_rate'] == 120 + 2 * index for r in records)


def test_FitSingleSessionIsOneActivity(fakeFitDecoder):
    fakeFitDecoder.append(makeFitMessages([('running', 0, 30, 5000.0)]))
    activities = fitact.FitActivity(io.BytesIO(), name='run.fit')

    assert len(activities) == 1
    summary = activities[0].summary()
    assert summary['sport'] == 'running'
    assert summary['distance_m'] == 5000.0
    assert len(activities[0].records()) == 180


def test_FitUnknownTimestamp(fakeFitDecoder):
    fakeFitDecoder.append(makeFitMessages(TRIATHLON))
    activities = fitact.FitActivity(io.BytesIO(), name='triathlon.fit')
    with pytest.raises(ValueError):
        activities.summarize_activity(START + timedelta(minutes=30))


def tcxActivity(sport, start, lat):
    times = [start + timedelta(seconds=10 * i) for i in range(3)]
    trackpoints = ''.join(f'''
        <Trackpoint>
          <Time>{t.strftime('%Y-%m-%dT%H:%M:%SZ')}</Time>
          <Position><LatitudeDegrees>{lat + i * 0.0001}</LatitudeDegrees><LongitudeDegrees>11.0</LongitudeDegrees></Position>
          <DistanceMeters>{i * 10.0}</DistanceMeters>
        </Trackpoint>''' for i, t in enumerate(times))
    stamp = start.strftime('%Y-%m-%dT%H:%M:%SZ')
    return f'''
    <Activity Sport="{sport}">
      <Id>{stamp}</Id>
      <Lap StartTime="{stamp}">
        <TotalTimeSeconds>20</TotalTimeSeconds>
        <DistanceMeters>20</DistanceMeters>
        <Track>{trackpoints}</Track>
      </Lap>
    </Activity>'''


def tcxTransition(start):
    return f'''
      <Transition StartTime="{start.strftime('%Y-%m-%dT%H:%M:%SZ')}">
        <TotalTimeSeconds>60</TotalTimeSeconds>
        <DistanceMeters>50</DistanceMeters>
      </Transition>'''


def test_TcxMultiSportSessionIsSplitIntoLegs():
    swim = START
    bike = START + timedelta(minutes=32)
    run = START + timedelta(minutes=93)
    other = START + timedelta(days=1)
    xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">
  <Activities>
    <MultiSportSession>
      <Id>{swim.strftime('%Y-%m-%dT%H:%M:%SZ')}</Id>
      <FirstSport>{tcxActivity('Other', swim, 48.0)}</FirstSport>
      <NextSport>{tcxTransition(swim + timedelta(minutes=30))}{tcxActivity('Biking', bike, 48.2)}</NextSport>
      <NextSport>{tcxTransition(bike + timedelta(minutes=60))}{tcxActivity('Running', run, 48.4)}</NextSport>
    </MultiSportSession>
    {tcxActivity('Running', other, 49.0)}
  </Activities>
</TrainingCenterDatabase>'''
    loaded = []
    activities = fitact.TcxActivities(io.BytesIO(xml.encode('utf-8')), name='multi.tcx', callback=loaded.append)

    assert len(activities) == 4
    assert len(loaded) == 4
    summaries = [activity.summary() for activity in activities]
    assert [s['timestamp'] for s in summaries] == [swim, bike, run, other]
    assert [s['sport'] for s in summaries] == ['moving', 'cycling', 'running', 'running']
    assert [s['start_lat'] for s in summaries] == [48.0, 48.2, 48.4, 49.0]
    assert all(s['distance_m'] == 20.0 for s in summaries)
