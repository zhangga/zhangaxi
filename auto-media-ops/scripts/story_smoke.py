"""Make an original 2 s offline toolchain check in a new temporary directory.

Run with python3 scripts/story_smoke.py after story_runtime.py prepare.
No inbox, episode, queue, publishing or network services are involved.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

LINE = "Look! It bounces!"
WIDTH, HEIGHT = 576, 1024
FPS = 30


def voice(model, voices):
    import numpy as np
    import soundfile as sf
    from kokoro_onnx import Kokoro

    tts = Kokoro(model, voices)
    style = 0.8 * tts.get_voice_style("af_bella") + 0.2 * tts.get_voice_style("af_heart")
    samples, rate = tts.create(LINE, voice=style, speed=0.93)
    if not 0.6 < len(samples) / rate < 1.8 or not 0.02 < np.abs(samples).max() <= 1:
        raise ValueError("配音长度或振幅异常")
    sf.write("voice.wav", samples, rate)
    # Contact sounds on the exact impact frames of the shader's three arcs.
    time = np.arange(2 * rate) / rate
    effects = np.zeros_like(time)
    for i, hit in enumerate((0.50, 1.30, 1.90)):
        t = np.maximum(0, time - hit)
        effects += 0.12 * (0.7**i) * np.exp(-34 * t) * np.sin(2 * np.pi * (110*t + 3*(1-np.exp(-60*t))))
    sf.write("bounce.wav", effects, rate)
    print(json.dumps({"speech_s": len(samples) / rate, "voice_hz": rate}))


# RIFE 4.9 four-scale midpoint inference, adapted from the local EP04 Mac
# retimer. Each side is divisible by 64, so there is no padding or cropping.
def retime(weights):
    import numpy as np
    import torch
    import torch.nn.functional as nn
    from PIL import Image

    torch.set_grad_enabled(False)
    net = {k: v.to("mps", torch.float16)
           for k, v in torch.load(weights, map_location="cpu", weights_only=True).items()}

    def conv(x, key, stride=1, transpose=False):
        op = nn.conv_transpose2d if transpose else nn.conv2d
        return op(x, net[key + ".weight"], net[key + ".bias"], stride, 1)

    def resize(x, scale):
        return nn.interpolate(x, scale_factor=scale, mode="bilinear", align_corners=False)

    def warp(x, flow):
        h, w = x.shape[-2:]
        y, z = torch.meshgrid(torch.linspace(-1, 1, h, device="mps"),
                              torch.linspace(-1, 1, w, device="mps"), indexing="ij")
        scale = torch.tensor([2 / (w - 1), 2 / (h - 1)], device="mps")
        grid = torch.stack((z, y), dim=2)[None] + flow.permute(0, 2, 3, 1) * scale
        return nn.grid_sample(x.float(), grid.clamp(-1, 1), align_corners=True).half()

    def encode(rgb):
        big = torch.as_tensor(rgb.copy(), device="mps", dtype=torch.float16).permute(2, 0, 1)[None] / 255
        small = nn.avg_pool2d(big, 2, 2)
        features = conv(conv(small, "encode.0", 2), "encode.1", 2, True)
        return big, torch.cat([small, features], 1)

    def midpoint(left, right):
        (a, x), (b, y) = left, right
        u, v = x, y
        alpha = torch.full_like(u[:, :1], 0.5)
        for i, scale in enumerate((8, 4, 2, 1)):
            inputs = [u[:, :3], v[:, :3], u[:, 3:], v[:, 3:], alpha]
            if i:
                inputs.extend([logits, (flow / scale).half()])
            prefix = f"block{i}."
            z = resize(torch.cat(inputs, 1), 1 / scale)
            for j in range(2):
                z = nn.leaky_relu(conv(z, prefix + f"conv0.{j}.0", 2), 0.2)
            for j in range(8):
                key = prefix + f"convblock.{j}."
                z = nn.leaky_relu(z + conv(z, key + "conv") * net[key + "beta"], 0.2)
            delta = resize(nn.pixel_shuffle(conv(z, prefix + "lastconv.0", 2, True), 2), scale)
            logits = delta[:, 4:5]
            offset = delta[:, :4].float() * scale
            flow = flow + offset if i else offset
            if i < 3:
                u, v = warp(x, flow[:, :2]), warp(y, flow[:, 2:])
        flow = resize(flow, 2) * 2
        blend = resize(torch.sigmoid(logits), 2)
        image = warp(a, flow[:, :2]) * blend + warp(b, flow[:, 2:]) * (1 - blend)
        return (image[0].permute(1, 2, 0) * 255 + 0.5).clamp(0, 255).byte().cpu().numpy()

    anchors = np.fromfile("metal.rgba", dtype=np.uint8).reshape(FPS + 1, HEIGHT, WIDTH, 4)[..., :3]
    previous = encode(anchors[0])
    with open("frames.rgb", "wb") as out:
        for index, rgb in enumerate(anchors[1:]):
            following = encode(rgb)
            mid = midpoint(previous, following)
            if np.array_equal(mid, rgb) or np.array_equal(mid, anchors[index]) or mid.std() < 10:
                raise ValueError("RIFE 中间帧异常")
            out.write(anchors[index].tobytes())
            out.write(mid.tobytes())
            previous = following
    overlays = sorted(Path("overlay").glob("*.png"))
    if len(overlays) != 120 or Image.open(overlays[45]).getchannel("A").getbbox() is None:
        raise ValueError("双语字幕层缺失")
    for index, path in enumerate(overlays[::2]):
        path.rename(f"cue-{index:03d}.png")
    print(json.dumps({"metal_frames": len(anchors), "rife_frames": FPS, "subtitle_frames": len(overlays)}))


# Procedural, shaded toy ball. Gravity is constant within each flight and the
# rebound speed decreases after every contact. No external image or video.
METAL = r"""
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <cstdio>
const char* code = R"metal(
#include <metal_stdlib>
using namespace metal;
kernel void paint(device uchar4* out [[buffer(0)]], constant float& t [[buffer(1)]],
                  uint2 p [[thread_position_in_grid]], uint2 size [[threads_per_grid]]) {
    float2 uv = (float2(p)+0.5)/float2(size);
    float h = t < 0.5 ? (0.25-t*t) : (t < 1.3 ? (t-0.5)*(1.3-t) :
              (t < 1.9 ? (t-1.3)*(1.9-t) : (t-1.9)*(2.35-t)));
    float x = 0.29 + t*0.21;
    float3 back = mix(float3(0.06,0.16,0.23),float3(0.17,0.52,0.57),smoothstep(0.,0.62,uv.y));
    float3 floor = mix(float3(0.38,0.70,0.65),float3(0.08,0.27,0.32),smoothstep(0.54,0.99,uv.y));
    float3 c = mix(back,floor,smoothstep(0.53,0.65,uv.y));
    float2 d = (uv-float2(x+0.04+h*0.2,0.637))/float2(0.17+h,0.023+h*0.06);
    c *= 1.0-(0.55-1.4*h)*exp(-dot(d,d)*1.6);
    float2 q = (uv-float2(x,0.53-h))/float2(0.19,0.106875);
    float r = length(q);
    if (r<1.0) {
        float3 n = float3(q,sqrt(max(0.0,1.-r*r)));
        float3 light = normalize(float3(-0.57,-0.79,0.55));
        float stripe = abs(dot(n, normalize(float3(sin(t*2.3),cos(t*2.3),0.26))));
        float3 paint = mix(float3(1.0,0.87,0.56),float3(1.,0.36,0.10),smoothstep(0.13,0.15,stripe));
        float3 ball = paint*(0.46+0.59*max(0.0,dot(light,n)));
        ball += 0.6*pow(max(dot(n,normalize(light+float3(0,0,1))),0.0),45.);
        ball += float3(0.08,0.25,0.27)*pow(1.0-n.z,2.);
        c = mix(c,ball,smoothstep(0.,0.012,1.-r));
    }
    out[p.y*size.x+p.x]=uchar4(uchar3(clamp(c*255.,0.,255.)),uchar(255));
}
)metal";
int main(int argc,char** argv) { @autoreleasepool {
    int w=atoi(argv[1]),h=atoi(argv[2]),count=atoi(argv[3]);
    id<MTLDevice> gpu=MTLCreateSystemDefaultDevice() ?: MTLCopyAllDevices().firstObject;
    if(!gpu){NSLog(@"No Metal device");return 1;}
    NSError* err=nil;
    id<MTLLibrary> lib=[gpu newLibraryWithSource:[NSString stringWithUTF8String:code] options:nil error:&err];
    if(!lib){NSLog(@"%@",err);return 2;}
    id<MTLComputePipelineState> ps=[gpu newComputePipelineStateWithFunction:[lib newFunctionWithName:@"paint"] error:&err];
    if(!ps){NSLog(@"%@",err);return 3;}
    id<MTLCommandQueue> queue=[gpu newCommandQueue];
    id<MTLBuffer> pixels=[gpu newBufferWithLength:w*h*4 options:MTLResourceStorageModeShared];
    for(int i=0;i<=count;i++) { @autoreleasepool {
        float t=2.f*i/count;
        id<MTLCommandBuffer> cmd=[queue commandBuffer];
        id<MTLComputeCommandEncoder> enc=[cmd computeCommandEncoder];
        [enc setComputePipelineState:ps];
        [enc setBuffer:pixels offset:0 atIndex:0];
        [enc setBytes:&t length:sizeof(t) atIndex:1];
        [enc dispatchThreads:MTLSizeMake(w,h,1) threadsPerThreadgroup:MTLSizeMake(8,8,1)];
        [enc endEncoding];[cmd commit];[cmd waitUntilCompleted];
        if(cmd.status != MTLCommandBufferStatusCompleted || fwrite(pixels.contents,1,w*h*4,stdout)!=w*h*4) return 4;
    }}
    return 0;
}}
"""


def main():
    import story_runtime

    baseline = story_runtime.runtime_report()
    if not baseline["ok"]:
        raise RuntimeError("、".join(baseline["missing"]))
    tool = baseline["tools"]
    result = Path(tempfile.mkdtemp(prefix="story-smoke-")).resolve()
    report = {"ok": False, "folder": str(result), "line": LINE}
    output = result / "bounce.mp4"
    script = Path(__file__).resolve()
    with tempfile.TemporaryDirectory(dir=result) as work:
        temp = Path(work)
        env = {**story_runtime.ENV, "HOME": work, "TMPDIR": work,
               "CLANG_MODULE_CACHE_PATH": str(temp / "compiler-cache")}

        def call(*cmd, stdout=subprocess.PIPE, extra=None):
            proc = subprocess.run([str(x) for x in cmd], stdout=stdout, stderr=subprocess.PIPE,
                                  env={**env, **(extra or {})}, stdin=subprocess.DEVNULL,
                                  cwd=temp, timeout=110)
            if proc.returncode:
                raise RuntimeError((proc.stderr or proc.stdout or b"command failed").decode(errors="replace")[-1600:])
            return proc.stdout

        report.update(json.loads(call(tool["audio_python"], "-I", "-B", script, "_voice",
                                      tool["kokoro"], tool["voices"])))
        (temp / "ball.mm").write_text(METAL)
        call(tool["clang"], "-std=c++17", "-O2", "-fobjc-arc", "-framework", "Foundation",
             "-framework", "Metal", "-isysroot", call(tool["xcrun"], "--show-sdk-path").decode().strip(),
             "ball.mm", "-o", "ball")
        with (temp / "metal.rgba").open("wb") as frames:
            call("./ball", WIDTH, HEIGHT, FPS, stdout=frames)

        studio = story_runtime.STUDIO
        for filename in ("package.json", "remotion.config.ts", "tsconfig.json"):
            shutil.copyfile(studio / filename, temp / filename)
        shutil.copytree(studio / "src", temp / "src")
        # Clone into the scratch volume so Webpack cannot change the studio cache.
        call("/bin/cp", "-cR", studio / "node_modules", temp / "node_modules")
        (temp / "public").mkdir()
        (temp / "props.json").write_text(json.dumps({
            "durationSeconds": 2,
            "cues": [{"id": 1, "start": 0.12, "end": 1.88,
                      "en": LINE, "zh": "看！它弹起来啦！", "kw": "bounces"}],
        }))
        call(tool["node"], "node_modules/.bin/remotion", "render", "src/index.ts",
             "SparkTemplate", "overlay", "--props=props.json", "--sequence", "--image-format=png",
             "--scale=0.5", "--concurrency=1", "--log=error", "--browser-executable=" + tool["chrome"])
        report.update(json.loads(call(tool["rife_python"], "-I", "-B", script, "_retime", tool["rife"])))

        ff = (tool["ffmpeg"], "-nostdin", "-v", "error")
        call(*ff, "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", FPS,
             "-i", "frames.rgb", "-framerate", FPS, "-i", "cue-%03d.png", "-i", "voice.wav",
             "-i", "bounce.wav", "-filter_complex",
             "[1:v]scale=576:1024,format=rgba[cap];[0:v][cap]overlay=shortest=1,format=yuv420p[v];"
             "[2:a]adelay=180[voice];[voice][3:a]amix=inputs=2:normalize=0:duration=longest[a]",
             "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "16", "-preset", "fast",
             "-c:a", "aac", "-ar", "48000", "-b:a", "128k", "-movflags", "+faststart", output)
        streams = json.loads(call(tool["ffprobe"], "-v", "error", "-of", "json", "-show_entries",
                                  "stream=codec_name,codec_type,nb_frames,width,height,duration,avg_frame_rate",
                                  output, extra={"DYLD_LIBRARY_PATH": tool["ffprobe_lib"]}))["streams"]
        video, audio = streams
        if (video["codec_name"], video["width"], video["height"], video["nb_frames"], video["avg_frame_rate"],
                audio["codec_name"]) != ("h264", WIDTH, HEIGHT, "60", "30/1", "aac"):
            raise ValueError("导出参数与预期不符")
        if any(abs(float(track["duration"]) - 2) > 0.025 for track in streams):
            raise ValueError("音视频长度异常")
        call(*ff, "-xerror", "-i", output, "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-")
        import array
        pcm = array.array("h", call(*ff, "-i", output, "-map", "0:a", "-ac", "1", "-ar", "48000",
                                     "-f", "s16le", "-"))
        # During this window the first contact has fully decayed and the next is still ahead.
        if max(map(abs, pcm[36000:56000])) < 500:
            raise ValueError("混音后听不到人声")
        report.update(ok=True, streams=streams, video=str(output))
    (result / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        main()
    elif sys.argv[1] == "_voice":
        voice(*sys.argv[2:])
    elif sys.argv[1] == "_retime":
        retime(*sys.argv[2:])
    else:
        raise SystemExit("用法 python3 scripts/story_smoke.py")
