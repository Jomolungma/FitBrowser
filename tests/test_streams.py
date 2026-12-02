"""open_activities() on open streams: the format is told from the content."""

import io
import zipfile
from datetime import timedelta

import pytest

from fitbrowser import fitact
from tests.test_multisport import START, TRIATHLON, makeFitMessages, tcxActivity, fakeFitDecoder  # pylint: disable=unused-import

STAMP = START.strftime('%Y-%m-%dT%H:%M:%SZ')

TCX = f'''<?xml version="1.0" encoding="UTF-8"?>
<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">
  <Activities>{tcxActivity('Running', START, 48.0)}</Activities>
</TrainingCenterDatabase>'''

LOGBOOK3 = f'''<?xml version="1.0" encoding="utf-8"?>
<Logbook xmlns="urn:uuid:D0EB2ED5-49B6-44e3-B13C-CF15BE7DD7DD">
  <Athlete><Activities>
    <Activity referenceId="a1" startTime="{STAMP}" timeZoneUtcOffset="2" categoryName="Running"
              totalDistance="5000" totalTime="1800" />
  </Activities></Athlete>
</Logbook>'''

GPX = f'''<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="Apple Health Export" xmlns="http://www.topografix.com/GPX/1/1">
  <trk><trkseg>
    <trkpt lat="48.0" lon="11.0"><ele>500</ele><time>{STAMP}</time></trkpt>
    <trkpt lat="48.001" lon="11.0"><ele>501</ele><time>{(START + timedelta(seconds=10)).strftime('%Y-%m-%dT%H:%M:%SZ')}</time></trkpt>
  </trkseg></trk>
</gpx>'''

# A FIT file header: header size 14, protocol, profile, data size, ".FIT", CRC.
FIT_HEADER = bytes([14, 0x20, 0x5c, 0x08, 0, 0, 0, 0]) + b'.FIT' + b'\0\0'


class Unseekable(io.RawIOBase):
    """A binary stream that can only be read front to back."""

    def __init__(self, data):
        self._stream = io.BytesIO(data)

    def readable(self):
        return True

    def readinto(self, buffer):
        data = self._stream.read(len(buffer))
        buffer[:len(data)] = data
        return len(data)


@pytest.mark.parametrize('data, expected', [
    (FIT_HEADER, fitact.FitActivity),
    (b'PK\x03\x04rest', fitact.ZippedActivities),
    (TCX.encode('utf-8'), fitact.TcxActivities),
    (LOGBOOK3.encode('utf-8'), fitact.Logbook3Activities),
    (GPX.encode('utf-8'), fitact.AppleHealthActivity),
    (b'\xef\xbb\xbf' + TCX.encode('utf-8'), fitact.TcxActivities),
    (b'\xff\xfe' + LOGBOOK3.replace('utf-8', 'utf-16').encode('utf-16-le'), fitact.Logbook3Activities),
    (b'  \r\n' + GPX.split('\n', 1)[1].encode('utf-8'), fitact.AppleHealthActivity),
])
def test_StreamClassFromContent(data, expected):
    stream = io.BytesIO(b'xx' + data)
    stream.seek(2)
    assert fitact._stream_class(stream) is expected  # pylint: disable=protected-access
    assert stream.tell() == 2


@pytest.mark.parametrize('data', [b'', b'garbage, not an activity file', b'<html><body/></html>',
                                  b'<?xml version="1.0"?><gpx xmlns="http://example.com/other"/>',
                                  b'<not even xml'])
def test_StreamClassRejectsOtherContent(data):
    with pytest.raises(ValueError):
        fitact.open_activities(io.BytesIO(data))


def test_OpenFitStream(fakeFitDecoder):
    fakeFitDecoder.append(makeFitMessages(TRIATHLON))
    activities = fitact.open_activities(io.BytesIO(FIT_HEADER))
    assert isinstance(activities, fitact.FitActivity)
    assert [s.summary()['sport'] for s in activities] == ['swimming', 'cycling', 'running']


def test_OpenTcxBytesAndTextStreams():
    for stream in (io.BytesIO(TCX.encode('utf-8')), io.StringIO(TCX.split('\n', 1)[1])):
        loaded = []
        activities = fitact.open_activities(stream, callback=loaded.append)
        assert isinstance(activities, fitact.TcxActivities)
        assert len(activities) == 1 and len(loaded) == 1
        assert activities[0].summary()['sport'] == 'running'


def test_OpenLogbook3Stream():
    activities = fitact.open_activities(io.StringIO(LOGBOOK3.split('\n', 1)[1]))
    assert isinstance(activities, fitact.Logbook3Activities)
    summary = activities[0].summary()
    assert summary['distance_m'] == 5000.0
    assert summary['timestamp'] == START


def test_OpenGpxStream():
    stream = io.BytesIO(GPX.encode('utf-8'))
    stream.name = 'route_2026-07-05_10.00am.gpx'
    activities = fitact.open_activities(stream)
    assert isinstance(activities, fitact.AppleHealthActivity)
    assert activities.name == stream.name
    assert len(activities[0].records()) == 2


def test_OpenUnseekableStream():
    activities = fitact.open_activities(io.BufferedReader(Unseekable(TCX.encode('utf-8'))))
    assert isinstance(activities, fitact.TcxActivities)
    assert len(activities) == 1


def test_OpenZipStream():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        archive.writestr('one.tcx', TCX)
        archive.writestr('two.logbook3', LOGBOOK3)
    buffer.seek(0)
    activities = fitact.open_activities(buffer)
    assert isinstance(activities, fitact.ZippedActivities)
    assert len(activities) == 1  # both start at the same time: merged into one


def test_OpenListOfStreams():
    other = TCX.replace(STAMP, (START + timedelta(days=1)).strftime('%Y-%m-%dT%H:%M:%SZ'))
    activities = fitact.open_activities([io.BytesIO(TCX.encode('utf-8')), io.StringIO(other)])
    assert isinstance(activities, fitact.MergedActivities)
    assert len(activities) == 2
