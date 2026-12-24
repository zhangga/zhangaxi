#!/usr/bin/env python3
"""Real-time local playback of two HD review cuts. No review or release writes."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile

from story_media import LABEL, REMOTION


NODE = Path("/opt/homebrew/bin/node")
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
ENV = {"PATH": "/opt/homebrew/bin:/usr/bin:/bin", "LC_ALL": "en_US.UTF-8"}
FILES = ("short.mp4", "long.mp4")
PLAYER = r"""
// A private DevTools pipe is local to this child process. No listening port,
// existing browser profile, web server, third-party modules or extensions.
const {spawn} = require('node:child_process');
const {pathToFileURL} = require('node:url');
const browser = spawn(process.argv[1], [
  '--headless=new', '--remote-debugging-pipe', '--user-data-dir=' + process.cwd() + '/profile-' + process.pid,
  '--no-first-run', '--no-default-browser-check', '--mute-audio', '--disable-sync',
  '--disable-background-networking', '--disable-component-update', '--disable-extensions',
  '--host-resolver-rules=MAP * ~NOTFOUND', '--use-mock-keychain', '--password-store=basic',
  '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
  '--disable-backgrounding-occluded-windows', '--autoplay-policy=no-user-gesture-required',
  'about:blank'
], {stdio:['ignore','ignore','ignore','pipe','pipe']});
let buffer='', next=0;
const pending=new Map();
function send(method,params={},sessionId){
  return new Promise((resolve,reject)=>{
    const id=++next;
    pending.set(id,{resolve,reject});
    browser.stdio[3].write(JSON.stringify({id,method,params,sessionId})+'\0');
  });
}
function failed(error){
  for (const entry of pending.values()) entry.reject(error);
  pending.clear();
}
browser.on('error',failed);
browser.on('exit',()=>failed(Error('Chrome exited before playback finished')));
browser.stdio[3].on('error',failed);
browser.stdio[4].setEncoding('utf8');
browser.stdio[4].on('data',data=>{
  const messages=(buffer+data).split('\0');
  buffer=messages.pop();
  for (const message of messages) {
    const reply=JSON.parse(message), request=pending.get(reply.id);
    if(!request) continue;
    pending.delete(reply.id);
    if(reply.error) request.reject(Error(reply.error.message));
    else request.resolve(reply.result);
  }
});

async function watch(filename){
  const v = document.createElement('video');
  document.body.appendChild(v);
  v.width=390; v.height=844;
  v.playbackRate=1;
  let stalls=0, waiting=0, rateChanges=0;
  v.onstalled=()=>stalls++;
  const ended=new Promise((resolve,reject)=>{
    v.onended=resolve;
    v.onerror=()=>reject(Error(v.error.message));
  });
  const ready=new Promise((resolve,reject)=>{
    v.oncanplaythrough=resolve;
    v.addEventListener('error',()=>reject(Error(v.error.message)));
  });
  v.preload='auto';
  v.src=filename;
  await ready;
  // Let the compositor present each paused first frame before measuring
  // playback. Opening another window during playback can drop early frames.
  await new Promise(resolve=>setTimeout(resolve,1500));
  v.onwaiting=()=>waiting++;
  v.onratechange=()=>rateChanges++;
  const start=performance.now();
  await v.play();
  await ended;
  const q=v.getVideoPlaybackQuality();
  return {duration:v.duration,elapsed:(performance.now()-start)/1000,rate:v.playbackRate,
          frames:q.totalVideoFrames,decoded:v.webkitDecodedFrameCount,dropped:q.droppedVideoFrames,
          audioBytes:v.webkitAudioDecodedByteCount,stalls,waiting,rateChanges};
}

async function run(file){
  const url=pathToFileURL(process.cwd()+'/player.html').href;
  const {targetId}=await send('Target.createTarget',{url:'about:blank',newWindow:true,width:390,height:844});
  const {sessionId}=await send('Target.attachToTarget',{targetId,flatten:true});
  const issue=(method,params)=>send(method,params,sessionId);
  await issue('Network.emulateNetworkConditions',{offline:true,latency:0,downloadThroughput:0,uploadThroughput:0});
  await issue('Page.navigate',{url});
  for (let i=0; i<100; i++) {
    await new Promise(resolve=>setTimeout(resolve,50));
    const page=await issue('Runtime.evaluate',{expression:'document.readyState==="complete" && document.URL'});
    if (page.result.value!==url) continue;
    const value=await issue('Runtime.evaluate',{
      expression:'('+watch.toString()+')('+JSON.stringify(file)+')',awaitPromise:true,returnByValue:true
    });
    if(value.exceptionDetails) throw Error(value.exceptionDetails.exception?.description || 'Video failed');
    return value.result.value;
  }
  throw Error('Local player did not load');
}
(async()=>{
  try {
    const values = await Promise.all(process.argv.slice(2).map(run));
    console.log(JSON.stringify(values));
  } catch (error) {
    console.error(error.message);
    process.exitCode=1;
  } finally {
    if(browser.exitCode===null && !browser.killed) {
      await send('Browser.close').catch(()=>browser.kill());
    }
  }
})();
"""


def _masters(rev: Path) -> list[Path]:
    folder = rev / "deliverables-staging/videos"
    for directory in (rev, folder.parent, folder):
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError("找不到独立的本轮高清审看目录")
    cuts = [p for p in folder.iterdir() if p.suffix.lower() in (".mp4", ".mov")]
    if len(cuts) != 2 or any(p.is_symlink() or not p.is_file() or p.suffix.lower() != ".mp4" for p in cuts):
        raise ValueError("原速实播需要两份独立的高清 MP4")
    labels = [LABEL.match(p.stem) for p in cuts]
    if (not all(labels) or labels[0][1] != labels[1][1] or
            float(labels[0][2]) == float(labels[1][2])):
        raise ValueError("需要同一集的精华版与长版")
    return sorted(cuts, key=lambda p: float(LABEL.match(p.stem)[2]))


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _metadata(path: Path) -> tuple[float, int]:
    result = subprocess.run(
        [REMOTION / "ffprobe", "-v", "error", "-of", "json", "-show_entries",
         "stream=codec_type,duration,width,height,nb_frames", "-protocol_whitelist", "file", path],
        env={**ENV, "DYLD_LIBRARY_PATH": str(REMOTION)}, capture_output=True, timeout=15, check=True,
    )
    try:
        streams = json.loads(result.stdout)["streams"]
        video, = [s for s in streams if s["codec_type"] == "video"]
        audio, = [s for s in streams if s["codec_type"] == "audio"]
        duration, frames = float(video["duration"]), int(video["nb_frames"])
        if (min(video["width"], video["height"]) < 1080 or frames <= 0 or
                not 0 < duration < math.inf or not abs(float(audio["duration"]) - duration) <= 0.1):
            raise ValueError
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError("需要高清成片与对应的完整音轨") from exc
    return duration, frames


def _watch(temp: Path, timeout: float, files=FILES) -> list:
    (temp / "player.html").write_text("<!doctype html><body></body>", encoding="utf-8")
    with subprocess.Popen(
        [NODE, "-e", PLAYER, CHROME, *files], cwd=temp, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
        env={**ENV, "HOME": str(temp), "TMPDIR": str(temp)},
    ) as proc:
        try:
            # Never let a corrupt duration keep the worker waiting indefinitely.
            stdout, stderr = proc.communicate(timeout=min(timeout, 3600))
        except subprocess.TimeoutExpired as exc:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate(timeout=5)
            raise ValueError("原速播放超时，检查解码或卡顿") from exc
        if proc.returncode:
            raise ValueError(f"Chrome 实播失败 {stderr.strip()[-500:]}")
        values = json.loads(stdout)
    if not isinstance(values, list) or len(values) != len(files):
        raise ValueError("没有收到完整实播记录")
    return values


class PlaybackStutter(ValueError):
    """A completed decode with playback contention. Eligible for one isolated retry."""


class PlaybackRetryFailed(ValueError):
    def __init__(self, name, first, reason):
        self.first = first
        row = first[name]
        super().__init__(f"{name} 首播丢帧 {row['dropped']}，卡顿 {row['stalls']}，等待 {row['waiting']}。"
                         f"单独重播未通过。{reason}")


def _verify(name: str, data: dict, duration: float, frames: int) -> None:
    fields = ("rate", "duration", "elapsed", "frames", "decoded", "audioBytes",
              "dropped", "stalls", "waiting", "rateChanges")
    if not isinstance(data, dict) or any(
        type(data.get(k)) not in (int, float) or not math.isfinite(data[k]) for k in fields
    ):
        raise ValueError(f"{name} 播放记录不完整")
    if (data["rate"] != 1 or data["rateChanges"] or abs(data["duration"] - duration) > 0.1
            or data["elapsed"] <= 0 or duration - data["elapsed"] >= 3
            or min(data["decoded"], data["frames"]) < max(1, frames - 2)
            or data["audioBytes"] <= 0 or any(type(data[k]) is not int or data[k] < 0
                                              for k in ("dropped", "stalls", "waiting"))):
        raise ValueError(f"{name} 原速播放异常，应有 {frames} 帧，实测 {data}")
    if data["dropped"] or data["stalls"] or data["waiting"]:
        raise PlaybackStutter(f"{name} 原速播放不流畅，实测 {data}")
    if data["elapsed"] - duration >= 3:
        raise ValueError(f"{name} 原速播放耗时异常，实测 {data}")


def _unchanged(rev, masters, metadata):
    if _masters(rev) != masters:
        raise ValueError("原速播放期间高清文件清单发生变化")
    for path, (_, _, digest) in zip(masters, metadata):
        if _sha(path) != digest:
            raise ValueError(f"原速播放期间文件发生变化 {path.name}")


def reusable(rev: Path, files: dict, report: dict) -> bool:
    """The worker has just hashed the exports. Verify saved playback against the actual streams."""
    if (not isinstance(report, dict) or report.get("ok") is not True
            or report.get("revision") != rev.name or report.get("player") != "Chrome offline"):
        return False
    cuts = report.get("cuts")
    hd = {k: v for k, v in files.items() if Path(k).parent == Path("videos")}
    if len(hd) != 2 or not isinstance(cuts, dict) or cuts.keys() != hd.keys():
        return False
    for name, digest in hd.items():
        data = cuts[name]
        if not isinstance(data, dict) or data.get("sha256") != digest:
            return False
        duration, frames = _metadata(rev / "deliverables-staging" / name)
        try:
            _verify(name, data, duration, frames)
        except ValueError:
            return False
    return True


def playback(rev: Path) -> dict:
    """Play both together, then retry only complete but stuttering cuts one at a time."""
    masters = _masters(rev)
    cuts = {}
    first = {}
    try:
        with tempfile.TemporaryDirectory(prefix="xm-play-") as root:
            temp = Path(root).resolve()
            metadata = []
            for path, filename in zip(masters, FILES):
                target = temp / filename
                shutil.copyfile(path, target)
                duration, frames = _metadata(target)
                if abs(float(LABEL.match(path.stem)[2]) - duration) > 0.1:
                    raise ValueError(f"{path.name} 时长与标注不符")
                metadata.append((duration, frames, _sha(target)))
            records = _watch(temp, max(m[0] for m in metadata) + 35)
            _unchanged(rev, masters, metadata)
            retry = []
            # Validate both results before starting another browser. A malformed
            # file, incomplete decode, missing audio, or changed hash is final.
            for index, (path, data, (duration, frames, digest)) in enumerate(zip(masters, records, metadata)):
                key = "videos/" + path.name
                try:
                    _verify(path.name, data, duration, frames)
                except PlaybackStutter:
                    first[key] = {**data, "sha256": digest}
                    retry.append((index, key))
                else:
                    cuts[key] = {**data, "sha256": digest}
            for index, key in retry:
                duration, frames, digest = metadata[index]
                try:
                    if _sha(temp / FILES[index]) != digest:
                        raise ValueError("实播副本发生变化")
                    data, = _watch(temp, duration + 35, (FILES[index],))
                    _unchanged(rev, masters, metadata)
                    _verify(masters[index].name, data, duration, frames)
                    cuts[key] = {**data, "sha256": digest}
                except (ValueError, OSError, subprocess.SubprocessError) as exc:
                    raise PlaybackRetryFailed(key, first, exc) from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f"本机实播工具不可用或文件异常 {exc}") from exc
    return {"ok": True, "revision": rev.name, "player": "Chrome offline",
            "cuts": cuts, "retried": first}


def main() -> int:
    parser = argparse.ArgumentParser(description="原速实播两版高清审看稿并输出 JSON 记录")
    parser.add_argument("revision", type=Path)
    try:
        record = playback(parser.parse_args().revision)
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc), "retried": getattr(exc, "first", {})}, ensure_ascii=False))
        return 1
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
