#!/usr/bin/env python3
"""Operations CLI. Only exchange versioned reports, statuses and finished videos."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import shutil
import sys

from handoff import (BRANCH, SLUG, checksum, commit, delivery_files, digest, git,
                     load_job, manifest, now, read, require, sync, write)

OPS = Path(__file__).resolve().parents[1]
WT = OPS / ".render-queue-wt"


def worktree(fetch=True, init=False):
    if not (WT / ".git").exists():
        require(not WT.exists(), f"Refusing to replace existing directory {WT}")
        if fetch:
            git(OPS, "fetch", "origin")
        remote = f"origin/{BRANCH}"
        if git(OPS, "rev-parse", "--verify", remote, check=False):
            # Detached checkout also works when the worker already has the branch checked out.
            git(OPS, "worktree", "add", "--detach", str(WT), remote)
        elif git(OPS, "rev-parse", "--verify", BRANCH, check=False):
            git(OPS, "worktree", "add", "--detach", str(WT), BRANCH)
        else:
            require(init, "Missing render-queue. Run init-branch --push once.")
            git(OPS, "worktree", "add", "--detach", "--no-checkout", str(WT), "HEAD")
            git(WT, "switch", "--orphan", BRANCH)
            (WT / "jobs").mkdir()
            (WT / "jobs/.gitkeep").touch()
            (WT / "README.md").write_text(
                "# render-queue\n\n视频任务、状态和交付物。流程见 main 的 auto-media-ops/runbooks/06_video_handoff.md。"
                "请勿合并到 main。\n", encoding="utf-8")
            (WT / ".gitattributes").write_text(
                "*.mp4 binary\n*.png binary\n*.jpg binary\n*.srt -text\n*.json text eol=lf\n",
                encoding="utf-8")
            git(WT, "add", "README.md", "jobs/.gitkeep", ".gitattributes")
            git(WT, "commit", "-m", "Initialize isolated video queue")
            return WT
    require(git(WT, "branch", "--show-current") in ("", BRANCH), "Wrong worktree branch")
    if fetch and not (init and not git(WT, "rev-parse", "--verify", f"origin/{BRANCH}", check=False)):
        sync(WT)
    return WT


def submit(args):
    ep = args.episode_dir.resolve()
    report = read(ep / "episode_script.json")
    brand = (OPS / "config/brand.yaml").read_text(encoding="utf-8")
    label = re.search(r'^\s*video_ai_label:\s*"([^"]+)"', brand, re.M)
    mf = manifest(report, ep.relative_to(OPS).as_posix(), label[1] if label else "AI 辅助制作")
    slug, rev = mf["slug"], mf["revision"]
    wt = worktree(fetch=args.push)
    job = wt / "jobs" / slug
    require(not job.is_symlink() and not job.parent.is_symlink(), "Invalid job directory")
    if (job / "status.json").exists():
        st = read(job / "status.json")
        old = read(job / "manifest.json")
        if old.get("revision") == rev:
            load_job(job)
            print(slug, rev, st["state"], "unchanged")
            if args.push:
                git(wt, "push", "origin", f"HEAD:refs/heads/{BRANCH}")
            return
        require(old["episode_dir"] == mf["episode_dir"], "Slug belongs to another episode")
        require(st["state"] not in ("rendering", "approved", "published"),
                "Active or released job. Use a new slug for another cut.")
        if (job / "delivery").is_dir():
            shutil.rmtree(job / "delivery")
    job.mkdir(parents=True, exist_ok=True)
    write(job / "episode_script.json", report)
    write(job / "manifest.json", mf)
    write(job / "status.json", dict(slug=slug, revision=rev, state="pending",
          submitted_at=now(), updated_at=now(), completed_shots=0, total_shots=len(report["shots"])))
    commit(wt, job, f"queue: submit {slug} {rev}", args.push)
    print("Submitted" if args.push else "Local only", slug, rev)


def verify_delivery(folder, report, st):
    require(st.get("engine") == "wan22" and st["completed_shots"] == len(report["shots"]),
            "Only a complete production delivery can be released")
    for name in delivery_files(report):
        path = folder / name
        require(path.is_file() and not path.is_symlink() and checksum(path) == st["files"][name],
                f"Wrong or missing file: {name}")


def copy_delivery(source, target, report, st):
    verify_delivery(source, report, st)
    require(target.resolve().is_relative_to(OPS / "content"), "Invalid delivery destination")
    target.mkdir(parents=True, exist_ok=True)
    for name in delivery_files(report):
        tmp = target / (name + ".part")
        require(not tmp.is_symlink(), f"Unsafe temporary file: {tmp}")
        shutil.copyfile(source / name, tmp)
        require(checksum(tmp) == st["files"][name], f"Failed to copy {name}")
        tmp.replace(target / name)
    write(target / "delivery.json", st)


def episode_for(mf, report):
    episode = (OPS / mf["episode_dir"]).resolve()
    require(episode.is_relative_to(OPS / "content"), "Invalid destination")
    path = episode / "episode_script.json"
    if path.exists():
        require(digest(read(path)) == mf["report_sha256"], f"Local report changed: {episode.name}")
    else:
        episode.mkdir(parents=True, exist_ok=True)
        write(path, report)
    return episode / "video"


def pull(args):
    if args.assemble:
        raise ValueError("Assembly runs on the GPU PC. Use pull without --assemble")
    wt = worktree(not args.no_fetch)
    found = 0
    for path in sorted(wt.glob("jobs/*/status.json")):
        job = path.parent
        if args.slug and args.slug != job.name:
            continue
        if read(path)["state"] not in ("done", "approved"):
            continue
        if read(job / "manifest.json").get("schema_version") != 2:
            print("Legacy clips require a v2 report:", job.name)
            continue
        mf, report, st = load_job(job)
        verify_delivery(job / "delivery", report, st)
        video = episode_for(mf, report)
        target = video / "review" / mf["revision"] if st["state"] == "done" else video
        copy_delivery(job / "delivery", target, report, st)
        print(st["state"], job.name, mf["revision"], target)
        found += 1
    if not found:
        print("No finished deliveries")


def update(args):
    require(SLUG.fullmatch(args.slug), "Invalid slug")
    wt = worktree(fetch=args.push)
    job = wt / "jobs" / args.slug
    mf, report, st = load_job(job)
    require(mf["revision"] == args.revision, "Revision changed. Run status and review the current cut")
    if args.action == "retry":
        stopped = (st["state"] == "rendering" and args.stopped_host
                   and args.stopped_host == st.get("worker_host"))
        require(st["state"] == "failed" or stopped, "Confirm the stopped host before reassigning")
        st.update(state="pending", worker_host=None, error=None)
    elif args.action == "approve":
        require(st["state"] == "done", "Only finished videos can be approved")
        video = episode_for(mf, report)
        verify_delivery(job / "delivery", report, st)
        review = video / "review" / args.revision
        verify_delivery(review, report, st)
        st.update(state="approved", approved_at=now())
    else:
        require(st["state"] == "approved", "Review and approve the finished video first")
        verify_delivery(episode_for(mf, report), report, st)
        st.update(state="published", published_at=now())
        shutil.rmtree(job / "delivery")
    st["updated_at"] = now()
    write(job / "status.json", st)
    commit(wt, job, f"queue: {args.action} {job.name} {args.revision}", args.push)
    if args.action == "approve":
        copy_delivery(review, video, report, st)
    print(job.name, st["revision"], st["state"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    for name in ("init-branch", "submit"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--push", action="store_true")
        if name == "submit":
            cmd.add_argument("episode_dir", type=Path)
    sub.add_parser("status").add_argument("--no-fetch", action="store_true")
    receive = sub.add_parser("pull")
    receive.add_argument("--no-fetch", action="store_true")
    receive.add_argument("--slug")
    receive.add_argument("--assemble", action="store_true", help=argparse.SUPPRESS)
    for name in ("approve", "mark-published", "retry"):
        cmd = sub.add_parser(name)
        cmd.add_argument("slug")
        cmd.add_argument("--revision", required=True)
        if name == "retry":
            cmd.add_argument("--stopped-host", help="Only after confirming this worker has stopped")
        cmd.add_argument("--push", action="store_true")
    args = p.parse_args()
    if args.action == "init-branch":
        wt = worktree(fetch=args.push, init=True)
        if args.push:
            git(wt, "push", "origin", f"HEAD:refs/heads/{BRANCH}")
        print(wt)
    elif args.action == "submit":
        submit(args)
    elif args.action == "status":
        for path in sorted(worktree(not args.no_fetch).glob("jobs/*/status.json")):
            st = read(path)
            print(path.parent.name, st.get("revision", "v1-needs-report"), st["state"],
                  f"{st['completed_shots']}/{st['total_shots']}", st.get("worker_host") or "-",
                  st.get("error") or "")
    elif args.action == "pull":
        pull(args)
    else:
        update(args)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        sys.exit(f"Queue error: {exc}")
