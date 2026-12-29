# # # Startup checks

init 50 python:
    import os

    if not os.path.isdir(ytm_globals.YT_SIG_DIRECTORY):
        try:
            os.makedirs(ytm_globals.YT_SIG_DIRECTORY)
        except Exception as e:
            store.ytm_utils.writeLog("Missing the cache folder. Failed to create a folder.", e)

    ytm_utils.isOnline()

# # # "GLOBALS" STUFF

init -5 python in ytm_globals:
    import re

    has_connection = None
    SEARCH_LIMIT = 25
    STREAM_REQUEST_ATTEMPTS = 3

    SCR_MENU_AREA = (835, 40, 440, 528)
    SCR_MENU_XALIGN = -0.05
    SCR_MENU_ANOTHER_SING = "_another_song"
    SCR_MENU_CHANGED_MIND = "_changed_mind"
    SCR_MENU_LAST_ITEMS = (
        ("I want to find another song.", SCR_MENU_ANOTHER_SING, False, False, 20),
        ("I changed my mind.", SCR_MENU_CHANGED_MIND, False, False, 0),
    )

    AUDIO_SIZE_LIMIT = 15 * 1048576
    REQUEST_CHUNK = 10485760
    WRITING_CHUNK = 262144

    GOOGLE = "http://www.google.com/"
    YOUTUBE = "https://www.youtube.com/"
    SEARCH = "results?search_query="
    WATCH = "watch?v="

    HEADERS = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept-Language": "en-US",
        "Content-Language": "en-US",
        "Accept-Charset": "utf8"
    }

    GAME_DIR = renpy.config.gamedir.replace("\\", "/")
    SUBMOD_DIR = GAME_DIR + "/Submods/YouTube Music/"
    YTDLP_PATH = SUBMOD_DIR + "yt-dlp.exe"
    DENO_PATH = SUBMOD_DIR + "deno.exe"
    SHORT_MUSIC_DIRECTORY = "/Submods/YouTube Music/temp/"
    FULL_MUSIC_DIRECTORY = GAME_DIR + SHORT_MUSIC_DIRECTORY
    YT_SIG_DIRECTORY = FULL_MUSIC_DIRECTORY + "/youtube-sigfuncs/"
    EXTENSION = ".mp3"

    first_pass = True
    audio_to_queue = {"title": "", "path": ""}
    is_playing = False
    search_history = []
    audio_history = []

init python in ytm_screen_utils:
    import store

    class YTMInputValue(store.InputValue):
        def __init__(self):
            self.default = True
            self.input_value = ""
            self.editable = True
            self.returnable = True

        def get_text(self):
            return self.input_value

        def set_text(self, s):
            if not isinstance(s, basestring):
                s = unicode(s)
            self.input_value = s

    def toggleChildScreenAnimation(new_value):
        _screen = renpy.get_screen("ytm_history_submenu")
        if _screen:
            _settings = _screen.scope.get("settings", None)
            if _settings:
                _settings["animate"] = new_value

    def setParentInputValue(new_input):
        _screen = renpy.get_screen("ytm_input_screen")
        if _screen:
            ytm_input = _screen.scope.get("ytm_input", None)
            if ytm_input:
                ytm_input.set_text(new_input)

init python in ytm_utils:
    import store
    import store.ytm_globals as ytm_globals
    import os
    import urllib2
    import re
    import json
    import subprocess
    from bs4 import UnicodeDammit
    from HTMLParser import HTMLParser
    from time import time
    from threading import Thread

# # # UTIL STUFF

    def writeLog(msg, e=None):
        if e is not None:
            e = " Exception: {0}".format(e)
            if not e.endswith("."):
                e += "."
        else:
            e = ""

        store.mas_submod_utils.writeLog(
            "[YTM ERROR]: {0}{1}\n".format(
                msg,
                e
            )
        )

    def _run_ytdlp(args):
        if not os.path.isfile(ytm_globals.YTDLP_PATH):
            writeLog("yt-dlp.exe not found at: " + ytm_globals.YTDLP_PATH)
            return None

        cmd = [
         os.path.normpath(ytm_globals.YTDLP_PATH),
         "--no-warnings",
         "--no-playlist",
         "--js-runtimes",
         "deno:" + os.path.normpath(ytm_globals.DENO_PATH)
         ] + args



        startupinfo = None
        creationflags = 0
        if os.name == "nt":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = 0
            creationflags = 0x08000000

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                startupinfo=startupinfo,
                creationflags=creationflags
            )
            out, err = proc.communicate()
            if proc.returncode != 0:
                writeLog("yt-dlp exited with error: {0}".format(err.strip()))
                return None
            return out
        except Exception as e:
            writeLog("Failed to execute yt-dlp.", e)
            return None

    def deleteFiles(path, extension, e_str=None):
        try:
            for file in os.listdir(path):
                if (
                    os.path.isfile(path + file)
                    and file.endswith(extension)
                ):
                    os.remove(path + file)
        except Exception as e:
            if not e_str:
                e_str = ""
            writeLog(e_str, e)

    def deleteCache():
        renpy.music.stop("music", 1)
        deleteFiles(
            ytm_globals.FULL_MUSIC_DIRECTORY,
            ytm_globals.EXTENSION,
            "Couldn't remove cache."
        )

    def deleteSignatures():
        deleteFiles(
            ytm_globals.YT_SIG_DIRECTORY,
            ".json",
            "Couldn't remove signatures."
        )

    def cleanUp():
        deleteCache()
        deleteSignatures()

    def fixPersistent():
        for audio in reversed(store.persistent._seen_audio.keys()):
            if isinstance(audio, store.AudioData):
                store.persistent._seen_audio.pop(audio)
                writeLog("Found bad data in persistent and removed it.")

    def addSearchHistory(search_request, value):
        entry = (search_request, value)
        if entry in ytm_globals.search_history:
            ytm_globals.search_history.remove(entry)
        ytm_globals.search_history.append(entry)

    def addAudioHistory(url):
        entry = url
        if entry in ytm_globals.audio_history:
            ytm_globals.audio_history.remove(entry)
        ytm_globals.audio_history.append(entry)

    def isOnline(force_update=False):
        if (
            force_update
            or not ytm_globals.has_connection
        ):
            try:
                request = urllib2.Request(
                    url=ytm_globals.GOOGLE,
                    headers=ytm_globals.HEADERS
                )
                urllib2.urlopen(
                    request,
                    timeout=15
                )
                ytm_globals.has_connection = True
            except Exception as e:
                if isinstance(e, urllib2.HTTPError) and e.code == 429:
                    ytm_globals.has_connection = True
                else:
                    writeLog("No connection.", e)
                    ytm_globals.has_connection = False

        return ytm_globals.has_connection

    def clean_string(string):
        if not string:
            return ""
        if isinstance(string, str):
            try:
                string = string.decode("utf-8", "replace")
            except Exception:
                pass
        if len(string) > 100:
            string = string[:95] + "(...)"
        string = string.strip().replace("[", "[[").replace("{", "{{")
        return string

# # # URL STUFF

    def isYouTubeURL(string):
        return ("/www.youtube.com/" in string or "/youtu.be/" in string or "/music.youtube.com/" in string)

    def isPlaylistURL(string):
        return "list=" in string

    def isSafeURL(string):
        return "https://" in string

    def makeSafeURL(string):
        if "http://" in string:
            return string.replace("http://", "https://", 1)
        elif "https://" in string:
            return string
        else:
            return "https://" + string

    def toSearchString(string):
        return re.sub(r"\s+", "+", re.sub(r"[^ a-zA-Z!_~`\"\'\d\(\)\^\*\\-]", "", string))

    def toSearchURL(string):
        string = toSearchString(string)
        if string:
            return ytm_globals.YOUTUBE + ytm_globals.SEARCH + string
        return ""

    def requestHTML(url):
        request = urllib2.Request(
            url=url,
            headers=ytm_globals.HEADERS
        )
        try:
            html = urllib2.urlopen(request, timeout=15).read()
        except Exception as e:
            writeLog("Failed to request HTML data.", e)
            return None
        return html

    def clearHTML(html):
        html_parser = HTMLParser()
        return html_parser.unescape(UnicodeDammit.detwingle(html))

# # # VIDEO STUFF

    def getSearchResults(search_request):
        videos_info = list()

        if not search_request:
            return videos_info

        if isinstance(search_request, unicode):
            query_str = search_request.encode("utf-8")
        else:
            query_str = str(search_request)

        raw_out = _run_ytdlp([
            "--flat-playlist",
            "--dump-json",
            "ytsearch{0}:{1}".format(ytm_globals.SEARCH_LIMIT, query_str)
        ])

        if not raw_out:
            return videos_info

        total_songs = 0
        for line in raw_out.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except Exception as e:
                writeLog("Failed to parse search result JSON.", e)
                continue

            title = clean_string(entry.get("title") or u"[An untitled video]")
            uploader = clean_string(entry.get("uploader") or entry.get("channel") or u"[Unknown author]")
            vid_id = entry.get("id")

            if not vid_id or len(vid_id) != 11:
                continue

            url = ytm_globals.YOUTUBE + ytm_globals.WATCH + str(vid_id)
            videos_info.append((title + u" - " + uploader, url))
            total_songs += 1
            if total_songs >= ytm_globals.SEARCH_LIMIT:
                break

        return videos_info

    def buildMenuList(videos_info):
        if not videos_info:
            return []

        return [
            (
                video_info[0],
                video_info[1],
                (video_info[1] not in ytm_globals.audio_history),
                False
            )
            for video_info in videos_info
        ]

    def getVideosFromPlaylist(url):
        if "/playlist?" not in url:
            url = re.sub(r"watch\?v=([-_0-9a-zA-Z]{11})\&", "playlist?", url)

        dirty_html = requestHTML(url)
        if not dirty_html:
            return []

        html = clearHTML(dirty_html)
        pattern = re.compile(r'"playlistVideoRenderer":\{"videoId":"([-_0-9a-zA-Z]{11})","thumbnail"')
        ids_list = re.findall(pattern, html)
        return [ytm_globals.YOUTUBE + "watch?v=" + id for id in ids_list]

# # # AUDIO STUFF

    def isBadStream(stream):
        return "manifest" in stream.url

    def fixStreamURL(stream_url):
        request = urllib2.Request(
            url=stream_url,
            headers=ytm_globals.HEADERS
        )
        try:
            xml = urllib2.urlopen(request, timeout=15).read()
            proper_url = xml.split('codecs="opus"', 1)[1].split("<BaseURL>", 1)[1].split("</BaseURL>")[0]
            if "ratebypass" not in proper_url:
                proper_url += "&ratebypass=yes"
            return proper_url
        except Exception as e:
            writeLog("Failed to request XML data.", e)
            return None

    def getAudioInfo(url):
        tries = ytm_globals.STREAM_REQUEST_ATTEMPTS
        while tries > 0:
            tries -= 1
            if isinstance(url, unicode):
                target_url = url.encode("utf-8")
            else:
                target_url = str(url)

            out_template = str(os.path.normpath(ytm_globals.FULL_MUSIC_DIRECTORY)) + "\\%(id)s.%(ext)s"

            raw_out = _run_ytdlp([
             "-f", "bestaudio/best",
             "--force-overwrites",
             "-x",
             "--audio-format", "mp3",
             "--ffmpeg-location", str(os.path.normpath(ytm_globals.SUBMOD_DIR)),
             "-o", out_template,
             "--print-json",
             target_url
             ])


            if not raw_out:
                if tries <= 0:
                    return None
                continue

            try:
                yt_dl_info = json.loads(raw_out.splitlines()[-1])
                title = clean_string(yt_dl_info.get("title") or u"[An untitled video]")
                uploader = clean_string(yt_dl_info.get("uploader") or yt_dl_info.get("channel") or u"[Unknown author]")
                vid_id = str(yt_dl_info.get("id"))
                ogg_path = ytm_globals.FULL_MUSIC_DIRECTORY + vid_id + ytm_globals.EXTENSION

                if not os.path.isfile(ogg_path):
                    writeLog("Converted ogg file not found: " + ogg_path)
                    return None

                return {
                    "title": title + u" - " + uploader,
                    "id": vid_id,
                    "url": ogg_path,
                    "size": os.path.getsize(ogg_path)
                }
            except Exception as e:
                writeLog("Failed to parse audio info from yt-dlp.", e)
                if tries <= 0:
                    return None
        return None
    
    def shouldCacheFirst(audio_size):
        return audio_size > ytm_globals.AUDIO_SIZE_LIMIT

    def findCache(audio_id):
        directory = ytm_globals.FULL_MUSIC_DIRECTORY + audio_id + ytm_globals.EXTENSION
        return os.path.isfile(directory)

    def bytesToAudioData(_bytes, name="Unknown"):
        return store.AudioData(_bytes, name)

    def cacheDataToRAM(url, content_size):
        cache = b""
        bottom_bracket = 0
        top_bracket = ytm_globals.REQUEST_CHUNK
        headers = dict(ytm_globals.HEADERS)
        headers.update({"Range": "bytes={0}-{1}".format(bottom_bracket, top_bracket)})

        try:
            request = urllib2.Request(url=url, headers=headers)
            response = urllib2.urlopen(request, timeout=15)

            while True:
                cache_buffer = response.read(ytm_globals.WRITING_CHUNK)
                if not cache_buffer:
                    break

                cache += cache_buffer
                cache_size = len(cache)

                if (
                    cache_size == top_bracket
                    and not cache_size == content_size
                ):
                    bottom_bracket = top_bracket
                    top_bracket += ytm_globals.REQUEST_CHUNK
                    headers["Range"] = "bytes={0}-{1}".format(bottom_bracket, top_bracket)
                    request = urllib2.Request(url=url, headers=headers)
                    response = urllib2.urlopen(request, timeout=15)

        except Exception as e:
            writeLog("Failed to cache audio data.", e)
            return None

        return cache

    def cacheDataToDisk(url, content_size, directory):
        cache_size = 0
        bottom_bracket = 0
        top_bracket = ytm_globals.REQUEST_CHUNK
        headers = dict(ytm_globals.HEADERS)
        headers.update({"Range": "bytes={0}-{1}".format(bottom_bracket, top_bracket)})

        try:
            request = urllib2.Request(url=url, headers=headers)
            response = urllib2.urlopen(request, timeout=15)

            with open(directory, 'wb') as audio_cache:
                while True:
                    cache_buffer = response.read(ytm_globals.WRITING_CHUNK)
                    if not cache_buffer:
                        break

                    cache_size += len(cache_buffer)
                    audio_cache.write(cache_buffer)

                    if (
                        cache_size == top_bracket
                        and not cache_size == content_size
                    ):
                        bottom_bracket = top_bracket
                        top_bracket += ytm_globals.REQUEST_CHUNK
                        headers["Range"] = "bytes={0}-{1}".format(bottom_bracket, top_bracket)
                        request = urllib2.Request(url=url, headers=headers)
                        response = urllib2.urlopen(request, timeout=15)

        except Exception as e:
            writeLog("Failed to cache audio data.", e)
            return None

        return directory

    def cacheFromRAM(_bytes, directory):
        try:
            with open(directory, 'wb') as audio_cache:
                audio_cache.write(_bytes)
        except Exception as e:
            writeLog("Failed to write cache on disk from RAM.", e)
            return False

        return True

    def playAudio(audio, name=None, loop=True, clear_queue=True, fadein=2, set_ytm_flag=True):
        if clear_queue:
            renpy.music.stop("music", 2)
            if name is not None:
                store.songs.current_track = name
            else:
                store.songs.current_track = "YouTube Music"
            store.songs.selected_track = store.songs.FP_NO_SONG
            store.persistent.current_track = store.songs.FP_NO_SONG

        try:
            renpy.music.queue(
                filenames=audio,
                channel="music",
                loop=loop,
                clear_queue=clear_queue,
                fadein=fadein,
                tight=False
            )
        except Exception as e:
            writeLog("Failed to play audio.", e)
            return False
        else:
            ytm_globals.is_playing = set_ytm_flag
            return True
        finally:
            try:
                store.persistent._seen_audio.pop(audio)
            except:
                pass

    def check_o31_spook():
        if (
            store.mas_isO31()
            and not store.persistent._mas_o31_in_o31_mode
            and store.persistent.current_track == store.songs.FP_NO_SONG
            and renpy.music.get_playing() is None
            and not store.songs.hasMusicMuted()
            and store.mas_isMoniHappy(higher=True)
            and store.mas_getEVL_shown_count("ytm_monika_find_music", 0) > 5
            and isOnline()
        ):
            spook_thread = Thread(target=_do_o31_spook)
            spook_thread.daemon = True
            spook_thread.start()

    def _do_o31_spook():
        start_ts = time()
        audio_info = getAudioInfo("https://youtu.be/J7XtCHxVUto")
        if audio_info:
            cache = cacheDataToRAM(audio_info["url"], audio_info["size"])
            end_ts = time()
            d_t = end_ts - start_ts
            if cache and d_t < 15:
                playAudio(
                    bytesToAudioData(cache, "Spook~"),
                    name="Spook~",
                    loop=False,
                    fadein=10,
                    set_ytm_flag=False
                )

# # # THREADING STUFF

init 5 python in ytm_threading:
    import store
    import store.ytm_globals as ytm_globals
    import store.ytm_utils as ytm_utils
    import store.mas_threading as mas_threading

    def _search_th(raw_search_request):
        return ytm_utils.buildMenuList(
            ytm_utils.getSearchResults(
                raw_search_request
            )
        )

    def _play_audio_th(url, video_id, video_title, audio_size, clear_queue):
        cache = ytm_utils.cacheDataToRAM(url, audio_size)
        if cache:
            audio = ytm_utils.bytesToAudioData(cache, video_id + ".opus")
            is_playing_audio = ytm_utils.playAudio(audio, name=video_title, clear_queue=clear_queue)
            if is_playing_audio:
                return cache
        return None

    def _get_audio_info_th(url):
        return ytm_utils.getAudioInfo(url)

    def _cache_from_RAM_th(_bytes, directory):
        return ytm_utils.cacheFromRAM(_bytes, directory)

    def _cache_from_URL_th(url, title, content_size, directory):
        cache = ytm_utils.cacheDataToDisk(url, content_size, directory)
        if cache:
            ytm_globals.audio_to_queue["title"] = title
            ytm_globals.audio_to_queue["path"] = directory.split(ytm_globals.GAME_DIR, 1)[1]
            store.pushEvent("ytm_monika_finished_caching_audio")
            return True
        return False

    def updateThreadArgs(thread, args):
        thread._th_args = args

    def resetThread(thread):
        thread._th_result = None
        thread._th_done = True
        thread.ready = True

    search_music = mas_threading.MASAsyncWrapper(_search_th)
    get_audio_info = mas_threading.MASAsyncWrapper(_get_audio_info_th)
    play_audio = mas_threading.MASAsyncWrapper(_play_audio_th)
    cache_audio_from_ram = mas_threading.MASAsyncWrapper(_cache_from_RAM_th)
    cache_audio_from_url = mas_threading.MASAsyncWrapper(_cache_from_URL_th)
