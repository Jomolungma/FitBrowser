#
#    Fit Browser
#
#    This program is free software: you can redistribute it and/or modify
#    it under the terms of the GNU General Public License as published by
#    the Free Software Foundation, either version 3 of the License, or
#    (at your option) any later version.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU General Public License for more details.
#
#    You should have received a copy of the GNU General Public License
#    along with this program.  If not, see <https://www.gnu.org/licenses/>.
#

"""
Classes and functions related to the HTTP server.
"""

import urllib
import threading
import http.server

class FitHttpRequestHandler(http.server.BaseHTTPRequestHandler):
    """
    HTTP request handler. Delegates to a callback class.
    """

    #
    # When receiving POST requests, do not accept more than this amount
    # of data.
    #

    POST_MAX_LENGTH_BYTES = 10000

    # Pylint complains "number of parameters was 3 in base class and is
    # now 3 in overriding method." Huh?
    # pylint: disable=arguments-differ
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        httpCode, httpHeaders = self.server.callback.getHttpHeaders(self.path)
        self.send_response(httpCode)
        if httpHeaders:
            for header, value in httpHeaders.items():
                self.send_header(header, value)
        self.end_headers()
        if httpCode == 200:
            self.server.callback.getFile(self.path, self.wfile)

    def getCgiData(self):
        contentLength = int(self.headers['Content-Length'])
        if contentLength <= 0 or contentLength >= FitHttpRequestHandler.POST_MAX_LENGTH_BYTES:
            raise Exception(f"Invalid content length {contentLength} for POST request.")
        postData = self.rfile.read(contentLength).decode("UTF-8")
        values = dict()
        for fieldData in postData.split("&"):
            field, value = fieldData.split("=")
            field = urllib.parse.unquote(field)
            value = urllib.parse.unquote(value)
            values[field.strip()] = value.strip()
        return values

    def do_POST(self):
        try:
            cgiDataFields = self.getCgiData()
        except:
            self.send_response(401)
            return
        httpCode, httpHeaders = self.server.callback.handlePost(self.path, cgiDataFields)
        self.send_response(httpCode)
        if httpHeaders:
            for header, value in httpHeaders.items():
                self.send_header(header, value)
        self.end_headers()
        if httpCode == 200:
            self.server.callback.getFile(self.path, self.wfile)

class FitHttpServer(http.server.ThreadingHTTPServer):
    """
    Wrapper for the standard Python HTTP server.
    """

    def __init__(self, manager, address, callback):
        self.manager = manager
        self.callback = callback
        super().__init__(address,  FitHttpRequestHandler)

    def __del__(self):
        self.manager.stop()

class FitHttpServerManager():
    """
    Wrapper to start the HTTP server in a separate thread.
    """

    def __init__(self, callback):
        self.thread = None
        self.server = None
        self.callback = callback
        self.config = {}

    def __del__(self):
        self.stop()

    def configure(self, configData):
        self.config = configData

    def start(self):
        hostName = self.config["hostName"] if "hostName" in self.config else "localhost"
        portNumber = self.config["portNumber"] if "portNumber" in self.config else 0
        self.server = FitHttpServer(self, (hostName, portNumber), self.callback)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.server = None
        if self.thread is not None:
            self.thread.join()
            self.thread = None

    @property
    def name(self):
        return self.server.server_name if self.server else None

    @property
    def port(self):
        return self.server.server_port if self.server else None

    @property
    def url(self):
        if not self.server:
            return None
        return "http://{0}:{1}/".format(self.config["hostName"], self.port)

class QuietDownloadStatistics:
    """
    Statistics collector that does not do anything, i.e., it is quiet.
    """

    def start(self, fileName):
        return self

    def oops(self, message):
        pass

    def update(self, bytesServed):
        pass

    def finish(self, success):
        pass

class ConsoleDownloadStatisticsHelper:
    """
    Statistics collector that prints information to the console.
    """

    def __init__(self, fileName):
        self.fileName = fileName

    def update(self, bytesServed):
        pass

    def finish(self, success):
        successOrFailure = "finished" if success else "failed"
        print("Download of \"" + self.fileName + "\" " + successOrFailure + ".")

class ConsoleDownloadStatistics:
    """
    Statistics collector that prints information to the console.
    """

    def start(self, fileName):
        print("Starting download of \"" + fileName + "\".")
        return ConsoleDownloadStatisticsHelper(fileName)

    def oops(self, message):
        print(message)

class HttpHtmlGlue:
    """
    This class is the glue between the HTTP request handler, which serves
    requests from the HTTP server, and the HTML resource generator, which
    is responsible for producing HTML.
    """

    def __init__(self, resourceGenerator):
        self.resourceGenerator = resourceGenerator
        self.statisticsCollector = QuietDownloadStatistics()

    def setStatisticsCollector(self, collector):
        self.statisticsCollector = collector

    def getHttpHeaders(self, httpPath):
        path = urllib.parse.unquote(httpPath)
        if path == "/":
            return 301, {"Location": "index.html"}

        if not self.hasFile(path):
            self.statisticsCollector.oops("Requested file \"" + path + "\" is not available.")
            return 404, None

        contentType = self.getContentTypeFromFileName(path)
        return 200, {"Content-Type": contentType}

    def handlePost(self, httpPath, postData):
        self.resourceGenerator.handlePost(httpPath, postData)
        return 301, {"Location": "/index.html"}

    def getFile(self, httpPath, wfile):
        path = urllib.parse.unquote(httpPath)
        updatecb = self.statisticsCollector.start(path)
        try:
            if self.resourceGenerator.hasFile(path):
                self.resourceGenerator.copyFile(path, wfile, updatecb)
            else:
                updatecb.finish(False)
                raise Exception("Oops: \"" + path + "\".")
            updatecb.finish(True)
        except ConnectionAbortedError:
            updatecb.finish(False)
        except ConnectionResetError:
            updatecb.finish(False)

    def hasFile(self, path):
        if self.resourceGenerator.hasFile(path):
            return True
        return False

    extToContentTypeMap = {
        "html": "text/html; charset=utf-8",
        "css":  "text/css; charset=utf-8",
        "js":   "text/javascript; charset=utf-8",
        "jpeg": "image/jpeg",
        "jpg":  "image/jpeg",
        "png":  "image/png",
        "webp": "image/webp",
        "svg":  "image/svg+xml",
        "ogg":  "audio/ogg",
        "opus": "audio/ogg",
        "mp3":  "audio/mpeg",
        "m4a":  "audio/mp4",
        "mp4":  "video/mp4",
        "mov":  "video/quicktime",
        "pdf":  "application/pdf",
        "json": "application/json"
    }

    def getContentTypeFromFileName(self, fileName):
        lastDot = fileName.rfind(".")
        if lastDot == -1:
            return None
        ext = fileName[lastDot+1:]
        if ext in HttpHtmlGlue.extToContentTypeMap:
            return HttpHtmlGlue.extToContentTypeMap[ext]
        return "application/octet-stream"
