#!/usr/bin/env python3
"""Operations CLI. Only exchange versioned reports, statuses and finished videos."""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import random
import re
import shutil
import sys

from story_media import cut_keys
from handoff import (BRANCH, JOB_VERSIONS, SLUG, checksum, commit, copy_frames, delivery_files,
                     digest, frame_hashes, frame_path, git, load_job, manifest, now, read,
                     require, sync, validate, write)

OPS = Path(__file__).resolve().parents[1]
WT = OPS / ".render-queue-wt"
VARIANT_SUFFIX = re.compile(r"-(?:v|r)(\d+)$")
LAB_SLUG = re.compile(r"lab-[a-z0-9][a-z0-9_-]{0,90}")


def is_current_episode(report):
    """Only this series is active on main. Other jobs stay in the shared queue for audit."""
    return (isinstance(report, dict) and report.get("niche_id") == "kids_sci"
            and report.get("column_id") == "kids_story")


def is_lab_trial(report, slug=None):
    """Isolated lab experiment packet. Never approvable, publishable, or counted in studio/ledger."""
    if not isinstance(report, dict):
        return False
    actual_slug = slug if slug is not None else report.get("slug", "")
    return (
        report.get("niche_id") == "lab"
        and report.get("column_id") == "lab_experiment"
        and report.get("lane") == "trial"
        and report.get("review_only") is True
        and report.get("publish_targets") == []
        and isinstance(actual_slug, str)
        and bool(LAB_SLUG.fullmatch(actual_slug))
        and report.get("slug") == actual_slug
    )


def is_queueable_episode(report, slug=None):
    """Packets allowed through the shared GPU render queue (current series or isolated lab trial)."""
    return is_current_episode(report) or is_lab_trial(report, slug)


def job_report(job):
    """Legacy v1 jobs lack a report and must never be treated as current work."""
    path = job / "episode_script.json"
    require(not job.is_symlink() and not path.is_symlink(), f"Unexpected link under {job.name}")
    return read(path) if path.is_file() else {}


def require_current_episode(report, slug):
    require(is_current_episode(report), f"Outside the current kids_sci/kids_story channel: {slug}")


def require_queueable_episode(report, slug):
    require(is_queueable_episode(report, slug), f"Outside the current kids_sci/kids_story channel: {slug}")


def brand_ai_label():
    brand = (OPS / "config/brand.yaml").read_text(encoding="utf-8")
    label = re.search(r'^\s*video_ai_label:\s*"([^"]+)"', brand, re.M)
    return label[1] if label else "AI 辅助制作"


def topic_group_for(report):
    gacha = report.get("gacha")
    if isinstance(gacha, dict) and isinstance(gacha.get("topic_group"), str) and gacha["topic_group"].strip():
        return gacha["topic_group"].strip()
    return VARIANT_SUFFIX.sub("", report["slug"])


def check_story_shots(folder: Path, report: dict) -> None:
    """Only new, project-linked submissions. Never revalidate collected shots against a later edit."""
    match = re.match(r"xm-(ep[0-9]{2,})-([0-9a-f]{12})-", folder.name)
    if not match or not is_current_episode(report) or "long" in cut_keys(match[1].upper()):
        return
    episode = match[1].upper()
    project = folder.parent / f"xiaoman-blue-{match[1]}-{match[2]}"
    if not project.exists():  # Standalone trials do not have a parent storyboard.
        return
    script = project / "episode_script.json"
    require(not project.is_symlink() and not script.is_symlink() and script.is_file(),
            f"请核对本集分镜：{project.name}")
    plan = read(script)
    require(is_current_episode(plan) and plan.get("slug") == project.name
            and plan.get("episode") == episode == report.get("episode", episode)
            and isinstance(plan.get("shots"), list), f"镜头包和分镜集号不符：{folder.name}")

    # A working timeline is optional during early shot tests. Both layouts used by the
    # series identify an edit with id and may name its underlying source with src.
    selected = None
    timeline = project / "timeline.json"
    if timeline.exists():
        require(timeline.is_file() and not timeline.is_symlink(), "本集时间轴不可链接")
        data = read(timeline)
        short = data.get("short") if isinstance(data, dict) else None
        rows = short.get("shots") if isinstance(short, dict) else short
        if isinstance(rows, list):
            selected = set()
            for row in rows:
                key = (row.get("src") or row.get("id") or row.get("shot_id")) if isinstance(row, dict) else row
                require(isinstance(key, str) and key.strip(), "请核对精华版时间轴镜头编号")
                selected.add(key)

    allowed = set()
    for shot in plan["shots"]:
        require(isinstance(shot, dict), "请核对本集分镜")
        key = shot.get("shot_id")
        source = shot.get("source_shot") or key
        require(isinstance(key, str) and key.strip() and isinstance(source, str) and source.strip(),
                "请核对分镜 shot_id 和底片 source_shot")
        if selected is None or key in selected or source in selected:
            allowed.add(source)
    for shot in report["shots"]:
        key = shot.get("shot_id")
        require(isinstance(key, str) and key.strip() and key in allowed,
                f"{folder.name} 的镜头 {key!r} 未列入精华版，请核对分镜和时间轴")


def episode_manifest(ep, report, label):
    validate(report)
    require_queueable_episode(report, report["slug"])
    rel = ep.relative_to(OPS / "content")
    require(len(rel.parts) == 2, "Expected content/YYYY-MM-DD/<slug>")
    check_story_shots(ep, report)
    return manifest(report, ep.relative_to(OPS).as_posix(), label, frame_hashes(ep, report))


def submit_dirs(episode_dirs, push=False, quiet=False, *, new_only=False):
    label = brand_ai_label()
    prepared = []
    seen_slugs = set()
    for raw_dir in episode_dirs:
        ep = Path(raw_dir).resolve()
        report = read(ep / "episode_script.json")
        mf = episode_manifest(ep, report, label)
        slug = mf["slug"]
        require(slug not in seen_slugs, f"Duplicate slug in batch: {slug}")
        seen_slugs.add(slug)
        prepared.append((ep, report, mf))

    wt = worktree(fetch=push)
    # Check every slug before writing any part of a batch. Reusing an archived
    # slug could otherwise replace the original report, keyframes and delivery.
    for _, _, mf in prepared:
        job = wt / "jobs" / mf["slug"]
        require(not job.is_symlink() and not job.parent.is_symlink(), "Invalid job directory")
        if job.exists():
            require(not new_only, f"Refusing to replace an existing job: {job.name}")
            require_queueable_episode(job_report(job), job.name)
    results = []
    for ep, report, mf in prepared:
        slug, rev = mf["slug"], mf["revision"]
        job = wt / "jobs" / slug
        previous = {}
        frames = mf.get("first_frames", {})
        if new_only:
            # Reserve an empty directory atomically. Even a concurrent submission
            # between preflight and this point must never enter revision replacement.
            job.mkdir(parents=True, exist_ok=False)
        elif (job / "status.json").exists():
            st = read(job / "status.json")
            old = read(job / "manifest.json")
            if old.get("revision") == rev:
                load_job(job)
                if not quiet:
                    print(slug, rev, st["state"], "unchanged")
                results.append({"slug": slug, "revision": rev, "state": st["state"], "status": "unchanged"})
                continue
            require(old["episode_dir"] == mf["episode_dir"], "Slug belongs to another episode")
            require(st["state"] not in ("rendering", "approved", "published"),
                    "Active or released job. Use a new slug for another cut.")
            if old.get("schema_version") == 3:
                previous = load_job(job, verify_inputs=False)[0]["first_frames"]
            for name in frames.keys() - previous.keys():
                require(not frame_path(job, name).exists(), f"Existing untracked artwork: {name}")
            for name in previous.keys() - frames.keys():
                frame_path(job, name).unlink(missing_ok=True)
            if (job / "delivery").is_dir():
                shutil.rmtree(job / "delivery")
        if not new_only:
            job.mkdir(parents=True, exist_ok=True)
        copy_frames(ep, job, frames, replace=bool(previous))
        write(job / "episode_script.json", report)
        write(job / "manifest.json", mf)
        write(job / "status.json", dict(slug=slug, revision=rev, state="pending",
              submitted_at=now(), updated_at=now(), completed_shots=0, total_shots=len(report["shots"])))
        commit(wt, job, f"queue: submit {slug} {rev}", push=False)
        if not quiet:
            print("Submitted" if push else "Local only", slug, rev)
        results.append({"slug": slug, "revision": rev, "state": "pending", "status": "submitted"})

    if push:
        sync(wt)
        git(wt, "push", "origin", f"HEAD:refs/heads/{BRANCH}")
    return results


def submit(args):
    submit_dirs(args.episode_dirs, push=args.push)


def reroll(args):
    require(1 <= args.count <= 10, "Count must be between 1 and 10")
    src = args.episode_dir.resolve()
    require(src.is_relative_to(OPS / "content"), "Episode directory must be under auto-media-ops/content")
    report = read(src / "episode_script.json")
    require_current_episode(report, report.get("slug", src.name))
    mf = episode_manifest(src, report, brand_ai_label())
    base = topic_group_for(report)
    if len(base) > 88:
        base = base[:88].rstrip("-_")
    require(SLUG.fullmatch(base), f"Invalid topic group base slug: {base}")

    existing_nums = [1]
    search_roots = [src.parent]
    if (WT / "jobs").is_dir():
        search_roots.append(WT / "jobs")
    for root in search_roots:
        for child in root.iterdir():
            if not child.is_dir():
                continue
            if child.name.startswith(base + "-"):
                m = VARIANT_SUFFIX.search(child.name)
                if m and child.name[:m.start()] == base:
                    existing_nums.append(int(m.group(1)))

    next_num = max(existing_nums) + 1
    rng = random.SystemRandom()
    src_gacha = report.get("gacha") if isinstance(report.get("gacha"), dict) else {}
    topic_title = src_gacha.get("topic_title") or report["title"]

    created_dirs = []
    created_info = []
    for offset in range(args.count):
        vnum = next_num + offset
        new_slug = f"{base}-v{vnum}"
        require(SLUG.fullmatch(new_slug), f"Invalid generated slug: {new_slug}")
        dest = src.parent / new_slug
        require(not dest.exists(), f"Variant directory already exists: {dest}")
        new_report = copy.deepcopy(report)
        new_report["slug"] = new_slug
        seeds = []
        for idx, shot in enumerate(new_report["shots"], 1):
            old_seed = shot.get("seed", 100000 + idx * 137)
            new_seed = rng.randint(10_000_000, 2_000_000_000)
            while new_seed == old_seed:
                new_seed = rng.randint(10_000_000, 2_000_000_000)
            shot["seed"] = new_seed
            seeds.append(new_seed)
        label_text = (args.label or "").strip() or f"换种重抽 v{vnum}"
        if args.count > 1 and (args.label or "").strip():
            label_text = f"{label_text} #{offset + 1}"
        new_report["gacha"] = {
            "topic_group": base,
            "topic_title": topic_title,
            "variant_id": f"v{vnum}",
            "variant_kind": "reroll",
            "variant_label": label_text,
            "parent_slug": report["slug"],
            "created_at": now(),
        }
        dest.mkdir(parents=True, exist_ok=False)
        copy_frames(src, dest, mf.get("first_frames", {}))
        write(dest / "episode_script.json", new_report)
        for companion in ("master_brief.md", "social_captions.md", "hybrid_spec.json"):
            comp_src = src / companion
            if comp_src.is_file():
                shutil.copyfile(comp_src, dest / companion)
        created_dirs.append(dest)
        created_info.append({
            "slug": new_slug,
            "episode_dir": dest.relative_to(OPS).as_posix(),
            "variant_id": f"v{vnum}",
            "variant_label": label_text,
            "parent_slug": report["slug"],
            "seeds": seeds,
        })

    submitted = []
    if args.submit or args.push:
        submitted = submit_dirs(created_dirs, push=args.push, quiet=args.json)
        rev_map = {item["slug"]: item["revision"] for item in submitted}
        for item in created_info:
            item["revision"] = rev_map.get(item["slug"])

    if args.json:
        print(json.dumps({"created": created_info, "submitted": bool(args.submit or args.push), "pushed": bool(args.push)},
                         ensure_ascii=False, indent=2))
    else:
        for item in created_info:
            print("Rerolled", item["slug"], item["episode_dir"], item.get("revision") or "(not submitted)")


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


def verify_delivery(folder, report, st):
    expected_engine = report.get("render_engine") or "wan22"
    require(st.get("engine") == expected_engine and st["completed_shots"] == len(report["shots"]),
            "Only a complete delivery from the expected engine can be accepted")
    for name in delivery_files(report):
        path = folder / name
        require(path.is_file() and not path.is_symlink() and checksum(path) == st["files"][name],
                f"Wrong or missing file: {name}")


def copy_delivery(source, target, report, st):
    verify_delivery(source, report, st)
    require(target.resolve().is_relative_to(OPS / "content"), "Invalid delivery destination")
    target.mkdir(parents=True, exist_ok=True)
    for name in delivery_files(report):
        dest = target / name
        if dest.is_file() and not dest.is_symlink() and checksum(dest) == st["files"][name]:
            continue
        tmp = target / (name + ".part")
        require(not tmp.is_symlink(), f"Unsafe temporary file: {tmp}")
        shutil.copyfile(source / name, tmp)
        require(checksum(tmp) == st["files"][name], f"Failed to copy {name}")
        tmp.replace(dest)
    write(target / "delivery.json", st)


def clear_promoted_delivery(video_dir, report, revision):
    delivery_meta = video_dir / "delivery.json"
    if not delivery_meta.is_file():
        return
    try:
        current = read(delivery_meta)
    except Exception:
        return
    if current.get("revision") != revision:
        return
    for name in (*delivery_files(report), "delivery.json"):
        path = video_dir / name
        if path.is_file() and not path.is_symlink():
            path.unlink()


def episode_for(mf, report):
    episode = (OPS / mf["episode_dir"]).resolve()
    require(episode.is_relative_to(OPS / "content"), "Invalid destination")
    path = episode / "episode_script.json"
    if path.exists():
        require(digest(read(path)) == mf["report_sha256"], f"Local report changed: {episode.name}")
    episode.mkdir(parents=True, exist_ok=True)
    copy_frames(WT / "jobs" / mf["slug"], episode, mf.get("first_frames", {}))
    if not path.exists():
        write(path, report)
    return episode / "video"


def pull_deliveries(*, slug=None, slugs=None, fetch=True, quiet=False):
    wt = worktree(fetch)
    wanted = set(slugs) if slugs is not None else ({slug} if slug else None)
    pulled = []
    for path in sorted(wt.glob("jobs/*/status.json")):
        job = path.parent
        if wanted is not None and job.name not in wanted:
            continue
        rep = job_report(job)
        allowed = is_queueable_episode(rep, job.name) if wanted is not None else is_current_episode(rep)
        if not allowed:
            require(not slug, f"Outside the current kids_sci/kids_story channel: {job.name}")
            continue
        if read(path)["state"] not in ("done", "approved"):
            continue
        if read(job / "manifest.json").get("schema_version") not in JOB_VERSIONS:
            if not quiet:
                print("Legacy clips require a v2 report:", job.name)
            continue
        mf, report, st = load_job(job)
        if wanted is not None:
            require_queueable_episode(report, job.name)
        else:
            require_current_episode(report, job.name)
        verify_delivery(job / "delivery", report, st)
        video = episode_for(mf, report)
        target = video / "review" / mf["revision"] if st["state"] == "done" else video
        copy_delivery(job / "delivery", target, report, st)
        if not quiet:
            print(st["state"], job.name, mf["revision"], target)
        pulled.append({"slug": job.name, "revision": mf["revision"], "state": st["state"], "target": str(target)})
    return pulled


def pull(args):
    if args.assemble:
        raise ValueError("Assembly runs on the GPU PC. Use pull without --assemble")
    pulled = pull_deliveries(slug=args.slug, fetch=not args.no_fetch, quiet=False)
    if not pulled:
        print("No finished deliveries")


def update(args):
    require(SLUG.fullmatch(args.slug), "Invalid slug")
    wt = worktree(fetch=args.push)
    job = wt / "jobs" / args.slug
    mf, report, st = load_job(job)
    require(mf["revision"] == args.revision, "Revision changed. Run status and review the current cut")
    if args.action in ("approve", "mark-published"):
        require(not report.get("review_only") and args.slug != "video-trial-20261218",
                "Review-only trial. Do not approve or publish this revision.")
        require_current_episode(report, args.slug)
    else:
        require_queueable_episode(report, args.slug)
    was_approved = False
    if args.action == "retry":
        stopped = (st["state"] == "rendering" and args.stopped_host
                   and args.stopped_host == st.get("worker_host"))
        require(st["state"] == "failed" or stopped, "Confirm the stopped host before reassigning")
        st.update(state="pending", worker_host=None, error=None, error_log=None, error_log_tail=None)
    elif args.action == "approve":
        require(st["state"] == "done", "Only finished videos can be approved")
        video = episode_for(mf, report)
        verify_delivery(job / "delivery", report, st)
        review = video / "review" / args.revision
        verify_delivery(review, report, st)
        st.update(state="approved", approved_at=now())
    elif args.action == "reject":
        require(st["state"] in ("done", "pending", "failed", "approved"),
                "Only pending, failed, done, or un-published approved jobs can be rejected")
        was_approved = st["state"] == "approved"
        if (job / "delivery").is_dir():
            shutil.rmtree(job / "delivery")
        st.update(state="rejected", rejected_at=now(), reject_reason=(args.reason or "").strip() or None)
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
        for extra in ("hybrid.mp4", "hybrid_preview.png"):
            src_extra = review / extra
            if src_extra.is_file() and not src_extra.is_symlink():
                shutil.copyfile(src_extra, video / extra)
    elif args.action == "reject" and was_approved:
        vid_dir = (OPS / mf["episode_dir"]).resolve() / "video"
        clear_promoted_delivery(vid_dir, report, args.revision)
        for extra in ("hybrid.mp4", "hybrid_preview.png"):
            p_extra = vid_dir / extra
            if p_extra.is_file() and not p_extra.is_symlink():
                p_extra.unlink()
    print(job.name, st["revision"], st["state"])


def status_cmd(args):
    wt = worktree(not args.no_fetch)
    items = []
    for path in sorted(wt.glob("jobs/*/status.json")):
        job = path.parent
        st = read(path)
        report = job_report(job) if args.active or args.lab or args.json else {}
        if args.lab:
            if st["state"] in ("published", "rejected") or not is_lab_trial(report, job.name):
                continue
        elif args.active and (st["state"] in ("published", "rejected") or not is_current_episode(report)):
            continue
        if not args.json:
            print(job.name, st.get("revision", "v1-needs-report"), st["state"],
                  f"{st['completed_shots']}/{st['total_shots']}", st.get("worker_host") or "-",
                  st.get("error") or "")
            if st["state"] == "failed" and st.get("error_log_tail"):
                log_label = st.get("error_log") or "worker.log"
                print(f"  --- {log_label} tail ---")
                for line in str(st["error_log_tail"]).splitlines():
                    print(f"  | {line}")
            continue
        mf = read(job / "manifest.json") if (job / "manifest.json").is_file() else {}
        delivery_dir = job / "delivery"
        delivery_bytes = (sum(p.stat().st_size for p in delivery_dir.iterdir() if p.is_file())
                          if delivery_dir.is_dir() else 0)
        items.append({
            "slug": job.name,
            "revision": st.get("revision", "v1-needs-report"),
            "schema_version": mf.get("schema_version", 1),
            "first_frame_shots": sum("first_frame" in s for s in report.get("shots", [])),
            "first_frame_sha256": st.get("first_frame_sha256", {}),
            "episode_dir": mf.get("episode_dir", ""),
            "title": report.get("title", ""),
            "review_only": bool(report.get("review_only") or job.name == "video-trial-20261218"),
            "niche_id": report.get("niche_id", ""),
            "column_id": report.get("column_id", ""),
            "orientation": report.get("orientation", mf.get("orientation", "vertical")),
            "bgm": report.get("bgm", ""),
            "gacha": report.get("gacha") if isinstance(report.get("gacha"), dict) else None,
            "state": st["state"],
            "completed_shots": st.get("completed_shots", 0),
            "total_shots": st.get("total_shots", 0),
            "worker_host": st.get("worker_host"),
            "engine": st.get("engine"),
            "elapsed_sec": st.get("elapsed_sec"),
            "submitted_at": st.get("submitted_at"),
            "updated_at": st.get("updated_at"),
            "approved_at": st.get("approved_at"),
            "rejected_at": st.get("rejected_at"),
            "reject_reason": st.get("reject_reason"),
            "published_at": st.get("published_at"),
            "error": st.get("error"),
            "error_log": st.get("error_log"),
            "error_log_tail": st.get("error_log_tail"),
            "delivery_bytes": delivery_bytes,
        })
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    init_cmd = sub.add_parser("init-branch")
    init_cmd.add_argument("--push", action="store_true")
    submit_cmd = sub.add_parser("submit")
    submit_cmd.add_argument("episode_dirs", nargs="+", type=Path)
    submit_cmd.add_argument("--push", action="store_true")
    reroll_cmd = sub.add_parser("reroll", help="Clone an episode script with fresh shot seeds for variant re-rendering")
    reroll_cmd.add_argument("episode_dir", type=Path)
    reroll_cmd.add_argument("--count", type=int, default=1)
    reroll_cmd.add_argument("--label", default="")
    reroll_cmd.add_argument("--submit", action="store_true")
    reroll_cmd.add_argument("--push", action="store_true")
    reroll_cmd.add_argument("--json", action="store_true")
    st_cmd = sub.add_parser("status")
    st_cmd.add_argument("--no-fetch", action="store_true")
    st_cmd.add_argument("--active", action="store_true", help="Only show active jobs for kids_sci/kids_story")
    st_cmd.add_argument("--lab", action="store_true", help="Only show active isolated lab experiment trials")
    st_cmd.add_argument("--json", action="store_true")
    receive = sub.add_parser("pull")
    receive.add_argument("--no-fetch", action="store_true")
    receive.add_argument("--slug")
    receive.add_argument("--assemble", action="store_true", help=argparse.SUPPRESS)
    for name in ("approve", "reject", "mark-published", "retry"):
        cmd = sub.add_parser(name)
        cmd.add_argument("slug")
        cmd.add_argument("--revision", required=True)
        if name == "retry":
            cmd.add_argument("--stopped-host", help="Only after confirming this worker has stopped")
        if name == "reject":
            cmd.add_argument("--reason", default="", help="Optional note for why this candidate was discarded")
        cmd.add_argument("--push", action="store_true")
    args = p.parse_args()
    if args.action == "init-branch":
        wt = worktree(fetch=args.push, init=True)
        if args.push:
            git(wt, "push", "origin", f"HEAD:refs/heads/{BRANCH}")
        print(wt)
    elif args.action == "submit":
        submit(args)
    elif args.action == "reroll":
        reroll(args)
    elif args.action == "status":
        status_cmd(args)
    elif args.action == "pull":
        pull(args)
    else:
        update(args)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        sys.exit(f"Queue error: {exc}")
