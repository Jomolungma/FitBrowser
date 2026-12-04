"""Elevation profile of an activity, as an SVG line graph of elevation
over distance.

- The X axis shows the distance in kilometers, from 0 to the activity's
  distance rounded up to the next full kilometer (11.5 km -> 0 .. 12),
  with a marker and a dashed vertical grid line at every full kilometer.
- The Y axis shows the elevation in meters, from the lowest elevation
  rounded down to the next 100 m to the highest one rounded up to the next
  100 m (e.g. 432 .. 781 m -> 400 .. 800), with a marker and a dashed
  horizontal grid line at every 100 m.

The SVG adapts to whatever box it is shown in - e.g. an <img> sized by a
CSS style sheet to the browser window's width and a fixed height - of any
shape, not only the shape of its default size:

- The plot area stretches to fill the box, less fixed margins in pixels
  for the axis labels (an <svg> inside a padded HTML <div> in a
  <foreignObject>); the profile and grid inside it are drawn in meters
  and stretched with preserveAspectRatio="none".
- Lines keep their width and dash pattern in screen pixels
  (vector-effect: non-scaling-stroke), and text keeps its size and shape:
  labels and tick marks are placed by percentages of the plot area, not
  scaled with it.
- Labels too close together to read are left out by CSS media queries on
  the box's width/height, which inside an SVG document evaluate against
  the SVG's own viewport: only every n-th marker is labeled then (n from
  LABEL_STEPS); grid lines and tick marks stay at every kilometer / 100 m.

This relies on the SVG being its own document (an <img>, <object>, CSS
background, or opened directly), not inlined into an HTML page, where its
<style> rules would apply to the whole page.

elevation_profile_svg(activity) returns the SVG document as a string;
main() is a command-line front end taking an activity file and the
activity's start timestamp:

    python -m fitbrowser.fitelevation activity.fit 2026-04-20T10:00:00-04:00 -o profile.svg
"""

import argparse
import math
import sys
import html

if __package__ == "fitbrowser":
    from .fitact import Activities, open_activities
else:
    from fitact  import Activities, open_activities

SVG_NS = 'http://www.w3.org/2000/svg'
XHTML_NS = 'http://www.w3.org/1999/xhtml'

# The default font size of the labels, in pixels. The pixel sizes below are
# for this font size; they scale with any other (see Layout).
FONT_SIZE = 12

# The margins around the plot area, in pixels, for the axis labels - these
# stay fixed at any image size. The SVG deliberately has no width/height of
# its own: given those, browsers scale the whole drawing - text included -
# from that size to the box an <img> is sized to.
MARGIN_LEFT = 60
MARGIN_RIGHT = 20
MARGIN_TOP = 20
MARGIN_BOTTOM = 45

# Tick marks are this long, in pixels, at any font size.
TICK_LENGTH = 5

# Labels closer together than this (in pixels) would overlap, so only every
# n-th marker is labeled then (n from LABEL_STEPS).
MIN_LABEL_SPACING_X = 30
MIN_LABEL_SPACING_Y = 16
LABEL_STEPS = (1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000)

ELEVATION_STEP_M = 100

# The elevation axis title, and the average width of a character of it in
# ems (about right for sans-serif fonts), to tell whether it fits.
Y_TITLE = 'Elevation (m)'
TEXT_WIDTH_EM = 0.5

STYLE = """
text {{ font-family: sans-serif; font-size: {font_size}px; fill: black; }}
line, polyline, rect {{ vector-effect: non-scaling-stroke; }}
.background {{ fill: white; }}
.grid {{ stroke: #bbb; stroke-width: 1px; stroke-dasharray: 4 4; }}
.tick {{ stroke: black; stroke-width: 1px; }}
.frame {{ fill: none; stroke: black; stroke-width: 1px; }}
.fill {{ fill: #4a90d9; fill-opacity: 0.2; stroke: none; }}
.profile {{ fill: none; stroke: #1f5fa8; stroke-width: 2px; stroke-linejoin: round; }}
.box {{
  box-sizing: border-box; width: 100%; height: 100%; margin: 0;
  padding: {top}px {right}px {bottom}px {left}px;
}}
.area {{ display: block; width: 100%; height: 100%; overflow: visible; }}
"""


class Layout:  # pylint: disable=too-few-public-methods,too-many-instance-attributes
    """Pixel sizes for labels of font_size pixels: the margins, label
    spacings and label offsets above, scaled by font_size / FONT_SIZE
    (rounded to 0.1 px), so that larger text still fits beside the plot.
    Tick marks stay TICK_LENGTH long; labels keep their distance from
    them in proportion.
    """

    def __init__(self, font_size=FONT_SIZE):
        if not (math.isfinite(font_size) and font_size > 0):
            raise ValueError(f'Invalid font size: {font_size}')
        scale = font_size / FONT_SIZE

        def scaled(value):
            return round(value * scale, 1)

        self.font_size = font_size
        self.left = scaled(MARGIN_LEFT)
        self.right = scaled(MARGIN_RIGHT)
        self.top = scaled(MARGIN_TOP)
        self.bottom = TICK_LENGTH + scaled(MARGIN_BOTTOM - TICK_LENGTH)
        self.spacing_x = scaled(MIN_LABEL_SPACING_X)
        self.spacing_y = scaled(MIN_LABEL_SPACING_Y)
        # Below the bottom edge: the km labels' baseline, the axis title's.
        self.x_label_y = TICK_LENGTH + scaled(13)
        self.x_title_y = TICK_LENGTH + scaled(32)
        # Left of the left edge: the elevation labels' right end, and the
        # (rotated) axis title's center, from the left edge of the image.
        self.y_label_x = -(TICK_LENGTH + scaled(3))
        self.y_title_x = scaled(14)


def elevation_profile_svg(activity, font_size=FONT_SIZE):
    """The elevation profile of activity (an fitact.Activity - anything
    with a records() method returning dicts with 'distance_m' and 'ele')
    as an SVG document string, which fills whatever box it is shown in
    (see the module docstring). It has no size of its own: a page
    embedding it must size it, or it gets a browser's default size for
    replaced elements, 300 x 150 pixels.

    font_size: the labels' size in pixels (a number > 0); the margins
    around the plot grow or shrink with it.

    Records without an elevation are left out. Raises ValueError if no
    record has one, or for an invalid font_size.
    """
    layout = Layout(font_size)
    points = [(record['distance_m'], record['ele']) for record in activity.records()
              if record.get('ele') is not None and record.get('distance_m') is not None]
    if not points:
        raise ValueError('The activity has no elevation data.')

    # X axis: 0 .. next full kilometer (at least 1 km, for a 0 m activity).
    max_km = max(1, math.ceil(max(d for d, _ in points) / 1000))

    # Y axis: whole 100 m steps around the elevation range (at least one
    # step, for a perfectly flat activity at a multiple of 100 m).
    min_ele = math.floor(min(e for _, e in points) / ELEVATION_STEP_M) * ELEVATION_STEP_M
    max_ele = math.ceil(max(e for _, e in points) / ELEVATION_STEP_M) * ELEVATION_STEP_M
    if max_ele == min_ele:
        max_ele += ELEVATION_STEP_M
    ele_steps = (max_ele - min_ele) // ELEVATION_STEP_M

    # The plot area's data coordinates: x in meters of distance, y in
    # meters of elevation below max_ele (SVG's y axis points down).
    data_w, data_h = max_km * 1000, max_ele - min_ele

    media = (_label_media('x', 'width', layout.left + layout.right, layout.spacing_x, max_km)
             + _label_media('y', 'height', layout.top + layout.bottom, layout.spacing_y,
                            ele_steps))
    # The rotated elevation axis title is centered on the plot's height and
    # may reach into the margins, but not past the image's edges: centered
    # (height + top - bottom) / 2 down, its far end is within the image
    # from height >= title length + bottom - top (bottom being the larger
    # margin). In an image too short for it, it's left out rather than run
    # off the edge.
    title_length = len(Y_TITLE) * TEXT_WIDTH_EM * layout.font_size
    min_height = title_length + abs(layout.bottom - layout.top)
    media += (f'@media (max-height: {_fmt(min_height - 0.1)}px) '
              '{ .ytitle { display: none; } }\n')
    style = STYLE.format(font_size=_fmt(layout.font_size), top=_fmt(layout.top),
                         right=_fmt(layout.right), bottom=_fmt(layout.bottom),
                         left=_fmt(layout.left))

    out = [
        f'<svg xmlns="{SVG_NS}">',
        f'<style>{style}{media}</style>',
        '<rect class="background" width="100%" height="100%"/>',
        # The plot area: an HTML <div> filling the image, its padding the
        # margins, holds an <svg> sized by HTML layout to what's left -
        # the one way to size it "100% less some pixels" that browsers
        # support (CSS calc() on a nested <svg>'s width/height isn't, in
        # Chrome).
        '<foreignObject width="100%" height="100%">',
        f'<div xmlns="{XHTML_NS}" class="box">',
        f'<svg xmlns="{SVG_NS}" class="area">',
        f'<svg width="100%" height="100%" viewBox="0 0 {data_w} {data_h}" '
        'preserveAspectRatio="none" overflow="visible">',
    ]

    # Inside the stretched plot: dashed grid lines at every full kilometer
    # and every 100 m (the outermost ones are the frame), then the profile
    # - a lightly filled area under the elevation line.
    for km in range(1, max_km):
        out.append(f'<line class="grid" x1="{km * 1000}" y1="0" x2="{km * 1000}" y2="{data_h}"/>')
    for step in range(1, ele_steps):
        y = data_h - step * ELEVATION_STEP_M
        out.append(f'<line class="grid" x1="0" y1="{y}" x2="{data_w}" y2="{y}"/>')

    line = ' '.join(f'{_fmt(d)},{_fmt(max_ele - e)}' for d, e in points)
    area = f'{_fmt(points[0][0])},{data_h} {line} {_fmt(points[-1][0])},{data_h}'
    out.append(f'<polygon class="fill" points="{area}"/>')
    out.append(f'<polyline class="profile" points="{line}"/>')
    out.append(f'<rect class="frame" width="{data_w}" height="{data_h}"/>')
    out.append('</svg>')

    # Along the bottom edge (a 1 px high strip there, so that offsets
    # below it are in pixels): tick marks and labels at every kilometer,
    # and the axis title. These strips are 1 px, not 0, thick: a nested
    # <svg> with a zero width or height isn't rendered at all in Firefox
    # (as SVG 1.1 specifies), whatever its overflow.
    out.append('<svg y="100%" width="100%" height="1" overflow="visible">')
    for km in range(max_km + 1):
        x = _pct(km / max_km)
        out.append(f'<line class="tick" x1="{x}" y1="0" x2="{x}" y2="{TICK_LENGTH}"/>')
        out.append(f'<text class="{_label_classes("x", km)}" x="{x}" '
                   f'y="{_fmt(layout.x_label_y)}" text-anchor="middle">{km}</text>')
    out.append(f'<text x="50%" y="{_fmt(layout.x_title_y)}" text-anchor="middle">'
               f'{html.escape("Distance (km)")}</text>')
    out.append('</svg>')

    # Along the left edge (a 1 px wide strip): tick marks and labels at
    # every 100 m, and the axis title, rotated.
    out.append('<svg width="1" height="100%" overflow="visible">')
    for step in range(ele_steps + 1):
        y = _pct(1 - step / ele_steps)
        out.append(f'<line class="tick" x1="-{TICK_LENGTH}" y1="{y}" x2="0" y2="{y}"/>')
        out.append(f'<text class="{_label_classes("y", step)}" x="{_fmt(layout.y_label_x)}" '
                   f'y="{y}" text-anchor="end" dominant-baseline="middle">'
                   f'{min_ele + step * ELEVATION_STEP_M}</text>')
    out.append(f'<svg x="{_fmt(layout.y_title_x - layout.left)}" y="50%" width="1" height="1" '
               'overflow="visible">'
               '<text class="ytitle" transform="rotate(-90)" text-anchor="middle">'
               f'{html.escape(Y_TITLE)}</text></svg>')
    out.append('</svg>')

    out.append('</svg></div></foreignObject>')
    out.append('</svg>')
    return '\n'.join(out) + '\n'


def _label_classes(axis, index):
    # A label's classes: '<axis>l', plus '<axis>s<n>' for every n in
    # LABEL_STEPS that index is a multiple of - i.e. every label step at
    # which this label is shown.
    return ' '.join([f'{axis}l'] + [f'{axis}s{n}' for n in LABEL_STEPS if index % n == 0])


def _label_media(axis, dimension, margins, min_spacing, intervals):
    # CSS media queries hiding the labels of one axis that would be too
    # close together. With the plot area (dimension - margins) pixels long
    # and split into intervals markers, label step n puts labels
    # (dimension - margins) / intervals * n pixels apart. So step n is in
    # use - the smallest step that fits - from dimension >= margins +
    # min_spacing * intervals / n up to where the previous step fits.
    rules = []
    upper = None
    for n in LABEL_STEPS:
        lower = margins + min_spacing * intervals / n
        last = n == LABEL_STEPS[-1] or lower <= margins + 1
        if upper is not None:  # step 1 (the widest range) hides nothing
            conditions = [f'(max-{dimension}: {_fmt(upper - 0.1)}px)']
            if not last:
                conditions.insert(0, f'(min-{dimension}: {_fmt(lower)}px)')
            rules.append(f'@media {" and ".join(conditions)} '
                         f'{{ .{axis}l:not(.{axis}s{n}) {{ display: none; }} }}')
        if last:
            break
        upper = lower
    return '\n'.join(rules) + '\n'


def _pct(fraction):
    return f'{_fmt(fraction * 100)}%'


def _fmt(value):
    # Coordinates rounded to 0.1 keep the SVG compact.
    return f'{value:.1f}'.rstrip('0').rstrip('.')


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Generate an SVG elevation profile (elevation over distance) of an activity.")
    parser.add_argument('activityFile',
                        help="The activity file (.fit, .tcx, .gpx, .logbook3 or .zip).")
    parser.add_argument('timestamp',
                        help="The activity's start time, e.g. 2026-04-20T10:00:00-04:00 or "
                             "2026-04-20T14:00:00Z; without a UTC offset, the local start time.")
    parser.add_argument('-o', '--output', default=None,
                        help="Write the SVG to this file instead of standard output.")
    parser.add_argument('--font-size', type=float, default=FONT_SIZE,
                        help=f"The labels' font size in pixels (default {FONT_SIZE}).")
    args = parser.parse_args(argv)
    if not (math.isfinite(args.font_size) and args.font_size > 0):
        parser.error(f"Invalid font size: {args.font_size}")

    try:
        when = Activities.parse_timestamp(args.timestamp)
    except ValueError:
        parser.error(f"Invalid timestamp: {args.timestamp}")

    activities = open_activities(args.activityFile)
    index = activities.findByTimestamp(when)
    if index < 0 or Activities.compare_timestamp(activities.list_activities()[index], when) != 0:
        available = ', '.join(t.isoformat() for t in activities.list_activities())
        print(f"No activity starts at {args.timestamp}. Available: {available}", file=sys.stderr)
        return 1

    try:
        svg = elevation_profile_svg(activities[index], args.font_size)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1

    if args.output:
        with open(args.output, 'w', encoding='utf-8') as file:
            file.write(svg)
    else:
        sys.stdout.write(svg)
    return 0


if __name__ == '__main__':
    sys.exit(main())
