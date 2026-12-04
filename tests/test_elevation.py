"""fitelevation: SVG elevation profile of an activity."""

import re
import xml.etree.ElementTree as ET

import pytest

from fitbrowser import fitelevation
from tests.dummyactivities import DummyActivities
from tests.test_streams import GPX, STAMP

SVG_NS = '{http://www.w3.org/2000/svg}'


class FakeActivity:
    """Just enough of an fitact.Activity for elevation_profile_svg."""

    def __init__(self, points):
        self._records = [{'distance_m': d, 'ele': e} for d, e in points]

    def records(self):
        return self._records


def labels(svg, anchor):
    """The text of every <text> element with the given text-anchor."""
    root = ET.fromstring(svg)
    return [t.text for t in root.iter(SVG_NS + 'text') if t.get('text-anchor') == anchor]


def dashed_lines(svg):
    root = ET.fromstring(svg)
    return [line for line in root.iter(SVG_NS + 'line') if line.get('class') == 'grid']


def test_axes_ranges():
    svg = fitelevation.elevation_profile_svg(FakeActivity([(0, 432.0), (5000, 781.4), (11500, 450.0)]))
    x_labels = [t for t in labels(svg, 'middle') if t.isdigit()]
    assert x_labels == [str(km) for km in range(13)]  # 0 .. 12
    assert labels(svg, 'end') == ['400', '500', '600', '700', '800']
    vertical = [l for l in dashed_lines(svg) if l.get('x1') == l.get('x2')]
    horizontal = [l for l in dashed_lines(svg) if l.get('y1') == l.get('y2')]
    assert len(vertical) == 11    # 1 .. 11 km; 0 and 12 are the frame
    assert len(horizontal) == 3   # 500, 600, 700 m


def test_exact_kilometer_and_flat():
    svg = fitelevation.elevation_profile_svg(FakeActivity([(0, 500.0), (3000, 500.0)]))
    assert [t for t in labels(svg, 'middle') if t.isdigit()] == ['0', '1', '2', '3']
    assert labels(svg, 'end') == ['500', '600']


def test_dummy_activities():
    activities = DummyActivities()
    svg = fitelevation.elevation_profile_svg(activities[DummyActivities.LOCH_NESS_START])
    assert labels(svg, 'end') == ['0', '100', '200', '300', '400']
    x_labels = [t for t in labels(svg, 'middle') if t.isdigit()]
    assert x_labels == [str(km) for km in range(44)]
    vertical = [l for l in dashed_lines(svg) if l.get('x1') == l.get('x2')]
    assert len(vertical) == 42
    polyline = next(ET.fromstring(svg).iter(SVG_NS + 'polyline'))
    assert len(polyline.get('points').split()) == len(DummyActivities.RECORDS[DummyActivities.LOCH_NESS_START])


def test_no_elevation():
    with pytest.raises(ValueError):
        fitelevation.elevation_profile_svg(FakeActivity([(0, None), (1000, None)]))


def test_main(tmp_path, capsys):
    path = tmp_path / 'route.gpx'
    path.write_text(GPX, encoding='utf-8')
    output = tmp_path / 'profile.svg'
    assert fitelevation.main([str(path), STAMP, '-o', str(output)]) == 0
    svg = output.read_text(encoding='utf-8')
    assert labels(svg, 'end') == ['500', '600']

    assert fitelevation.main([str(path), STAMP]) == 0
    assert capsys.readouterr().out == svg

    assert fitelevation.main([str(path), '2000-01-01T00:00:00Z']) == 1
    assert re.search('No activity starts at', capsys.readouterr().err)


def test_non_scaling_strokes():
    svg = fitelevation.elevation_profile_svg(FakeActivity([(0, 432.0), (5000, 781.4), (11500, 450.0)]))
    style = next(ET.fromstring(svg).iter(SVG_NS + 'style')).text
    assert 'line, polyline, rect { vector-effect: non-scaling-stroke; }' in style
    # Only lines, polylines and rects are stroked.
    stroked = {rule.split('{')[0].strip() for rule in style.split('}') if 'stroke:' in rule
               and 'stroke: none' not in rule}
    assert stroked == {'.grid', '.tick', '.frame', '.profile'}
    for cls in stroked:
        tags = {e.tag for e in ET.fromstring(svg).iter() if e.get('class') == cls[1:]}
        assert tags <= {SVG_NS + 'line', SVG_NS + 'polyline', SVG_NS + 'rect'}


def test_no_fixed_size():
    # A width/height on the root would make browsers scale the whole
    # drawing, text included, instead of laying it out for the box.
    root = ET.fromstring(fitelevation.elevation_profile_svg(FakeActivity([(0, 100.0), (900, 200.0)])))
    assert root.get('width') is None and root.get('height') is None
    assert root.get('viewBox') is None


def test_label_thinning():
    # Loch Ness: 43 km, 4 x 100 m. Every label exists; media queries hide
    # those that don't fit the box.
    svg = fitelevation.elevation_profile_svg(DummyActivities()[DummyActivities.LOCH_NESS_START])
    texts = {t.text: t.get('class') for t in ET.fromstring(svg).iter(SVG_NS + 'text')
             if (t.get('class') or '').startswith('xl')}
    assert texts['0'].split() == ['xl'] + [f'xs{n}' for n in fitelevation.LABEL_STEPS]
    assert texts['10'].split() == ['xl', 'xs1', 'xs2', 'xs5', 'xs10']
    style = next(ET.fromstring(svg).iter(SVG_NS + 'style')).text
    # Every label fits from 80 + 30 * 43 = 1370 px width: below that only
    # every 2nd, from 80 + 30 * 43 / 2 = 725 px; below that every 5th ...
    assert '@media (min-width: 725px) and (max-width: 1369.9px) { .xl:not(.xs2) { display: none; } }' in style
    assert '@media (min-width: 338px) and (max-width: 724.9px) { .xl:not(.xs5) { display: none; } }' in style
    assert '@media (min-width: 209px) and (max-width: 337.9px) { .xl:not(.xs10) { display: none; } }' in style
    # Y: 65 + 16 * 4 = 129 px height for every label, 97 px for every 2nd.
    assert '@media (min-width: 97px) and (max-width: 128.9px)' not in style
    assert '@media (min-height: 97px) and (max-height: 128.9px) { .yl:not(.ys2) { display: none; } }' in style


def test_no_zero_size_nested_svg():
    # Firefox doesn't render a nested <svg> with a zero width or height,
    # even with overflow="visible" - which hid every label there.
    svg = fitelevation.elevation_profile_svg(FakeActivity([(0, 100.0), (900, 200.0)]))
    for element in ET.fromstring(svg).iter(SVG_NS + 'svg'):
        assert element.get('width') not in ('0', '0%')
        assert element.get('height') not in ('0', '0%')


class EditedRecords(DummyActivities):
    """DummyActivities with every record passed through edit (a function
    of a record returning the record to keep, or None to drop it)."""

    def __init__(self, edit):
        super().__init__()
        self._edit = edit

    def extract_records(self, timestamp):
        records = (self._edit(record) for record in super().extract_records(timestamp))
        return [record for record in records if record is not None]


def without(key, keep_last=False):
    """An EditedRecords edit setting key to None in every record - except,
    with keep_last, the finish line one (42195 m)."""
    def edit(record):
        if not (keep_last and record['distance_m'] == 42195.0):
            record[key] = None
        return record
    return edit


@pytest.mark.parametrize('container, expected', [
    (DummyActivities(), True),
    (EditedRecords(without('ele')), False),
    (EditedRecords(without('distance_m')), False),
    (EditedRecords(lambda record: None), False),           # no records at all
    (EditedRecords(without('ele', keep_last=True)), True),  # one record is enough
])
def test_has_elevation_data(container, expected):
    activity = container[DummyActivities.LOCH_NESS_START]
    assert activity.has_elevation_data() is expected
    # ... which predicts whether elevation_profile_svg succeeds.
    if expected:
        assert fitelevation.elevation_profile_svg(activity).startswith('<svg')
    else:
        with pytest.raises(ValueError):
            fitelevation.elevation_profile_svg(activity)


def test_font_size_layout():
    # Default: the layout the module's constants describe.
    default = fitelevation.Layout()
    assert (default.left, default.right, default.top, default.bottom) == (60, 20, 20, 45)
    assert (default.x_label_y, default.x_title_y, default.y_label_x) == (18, 37, -8)
    # Twice the font size: margins and spacings double, tick marks don't.
    large = fitelevation.Layout(24)
    assert (large.left, large.right, large.top, large.bottom) == (120, 40, 40, 85)
    assert (large.spacing_x, large.spacing_y) == (60, 32)
    assert (large.x_label_y, large.x_title_y, large.y_label_x) == (31, 69, -11)
    with pytest.raises(ValueError):
        fitelevation.Layout(0)


def test_font_size_svg():
    activity = FakeActivity([(0, 432.0), (5000, 781.4), (11500, 450.0)])
    style = next(ET.fromstring(fitelevation.elevation_profile_svg(activity, 18)).iter(SVG_NS + 'style')).text
    assert 'font-size: 18px;' in style
    assert 'padding: 30px 30px 65px 90px;' in style
    # The default is unchanged by the parameter.
    assert fitelevation.elevation_profile_svg(activity) == fitelevation.elevation_profile_svg(activity, 12)


def test_font_size_cli(tmp_path):
    path = tmp_path / 'route.gpx'
    path.write_text(GPX, encoding='utf-8')
    output = tmp_path / 'profile.svg'
    assert fitelevation.main([str(path), STAMP, '-o', str(output), '--font-size', '16']) == 0
    assert 'font-size: 16px;' in output.read_text(encoding='utf-8')
    with pytest.raises(SystemExit):
        fitelevation.main([str(path), STAMP, '--font-size', '0'])


def test_y_title_hidden_when_too_short():
    activity = FakeActivity([(0, 432.0), (5000, 781.4), (11500, 450.0)])
    # 'Elevation (m)': 13 characters * 0.5 em, plus bottom less top margin.
    for font_size, limit in ((12, '102.9'), (18, '151.9')):
        svg = fitelevation.elevation_profile_svg(activity, font_size)
        style = next(ET.fromstring(svg).iter(SVG_NS + 'style')).text
        assert f'@media (max-height: {limit}px) {{ .ytitle {{ display: none; }} }}' in style
        assert any(t.get('class') == 'ytitle' for t in ET.fromstring(svg).iter(SVG_NS + 'text'))
