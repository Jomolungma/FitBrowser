"""Crawls the site a ResourceGenerator serves, starting at /index.html, and
checks that every local link can be generated - and, for a link with an
anchor (#fragment) to an HTML page, that the page has an element with that
id.
"""

import urllib.parse

import html5lib

from .fittesthelpers import generate, makeTestResourceGenerator

# Elements and the attribute holding the URL they refer to.
LINK_ATTRIBUTES = {
    'a': 'href',
    'area': 'href',
    'link': 'href',
    'img': 'src',
    'script': 'src',
    'iframe': 'src',
}


def elements(document):
    # html5lib's etree also yields comments, whose tag is not a string.
    return (element for element in document.iter() if isinstance(element.tag, str))


def collectAnchors(document):
    """The anchors a link into document can refer to: the id of every
    element, and the name of every <a>.
    """
    anchors = set()
    for element in elements(document):
        if element.get('id'):
            anchors.add(element.get('id'))
        if element.tag == 'a' and element.get('name'):
            anchors.add(element.get('name'))
    return anchors


def collectLinks(document):
    """The URLs that document's elements refer to, as written in the page."""
    for element in elements(document):
        attribute = LINK_ATTRIBUTES.get(element.tag)
        if attribute is not None and element.get(attribute):
            yield element.get(attribute)


class SiteChecker:
    """Follows the links of the pages a ResourceGenerator serves."""

    def __init__(self, rg):
        self.rg = rg
        self.anchors = {}  # path of each page loaded -> its anchors
        self.resources = set()  # paths of the non-HTML resources generated
        self.checkedAnchors = 0  # number of links with an anchor checked

    def checkPage(self, path):
        """Generate the HTML page at path - unless it has been already - and
        check all its links, recursively. Returns the page's anchors.
        """
        if path in self.anchors:
            return self.anchors[path]
        document = html5lib.parse(generate(self.rg, path), treebuilder='etree',
                                  namespaceHTMLElements=False)
        # Record this page's anchors before following its links, so that a
        # link back to it (from this page or one it links to) can be checked.
        self.anchors[path] = collectAnchors(document)
        for link in collectLinks(document):
            self.checkLink(path, link)
        return self.anchors[path]

    def checkLink(self, page, link):
        """Check link, as found on page (a path)."""
        url = urllib.parse.urlsplit(urllib.parse.urljoin(page, link))
        if url.scheme or url.netloc:
            return  # an external link, not served by the ResourceGenerator
        # The HTTP server unquotes the request path before looking it up.
        target = urllib.parse.unquote(url.path)
        fragment = urllib.parse.unquote(url.fragment)
        if target.endswith('.html'):
            anchors = self.checkPage(target)
            if fragment:
                assert fragment in anchors, \
                    f'{page} links to {link}, but {target} has no anchor "{fragment}"'
                self.checkedAnchors += 1
        elif target not in self.resources:
            generate(self.rg, target)
            self.resources.add(target)


def test_AllLinksAndAnchorsCanBeGenerated():
    rg = makeTestResourceGenerator()
    checker = SiteChecker(rg)
    checker.checkPage('/index.html')
    # Make sure the crawl got past the first page.
    assert len(checker.anchors) > 1
