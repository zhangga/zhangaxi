#!/usr/bin/env python3
"""
Generate 3D Animated Character Bible for 「噗噗和糯米」 (Pupu the Capybara + Nuomi the White Pomeranian).
Outputs under assets/ip/:
  - pupu_ref.png        : Pupu 3D character reference sheet (front + 3/4 + side turnaround)
  - nuomi_ref.png       : Nuomi 3D character reference sheet (front + 3/4 + side turnaround)
  - duo_room_ref.png    : Cozy shared apartment living room with both characters (scale + vibe anchor)
  - duo_avatar.png      : 1:1 unified profile avatar for Douyin / Shipinhao / Xiaohongshu / Bilibili / Kuaishou
"""

from __future__ import annotations

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from ark_media import BudgetTracker, generate_image  # noqa: E402

IP_DIR = ROOT / "assets" / "ip"

STYLE_CORE = (
    "High-craft 3D animated feature film character render in the style of Pixar and cozy designer vinyl toys, "
    "soft tactile plush fur micro-texture, warm soft studio global illumination, subsurface scattering, "
    "adorable rounded proportions, ultra-clean uncluttered rendering, no text, no labels, no watermarks, no letters."
)

PUPU_DESC = (
    "Pupu, an anthropomorphic chubby young capybara standing upright on two short legs, warm cocoa-brown short plush fur "
    "with slightly darker muzzle and tiny rounded brown ears, trademark ultra-calm half-lidded Zen eyes, gentle relaxed expression, "
    "wearing an oversized cozy oatmeal-cream knitted hoodie with a small caramel pocket patch, "
    "with one tiny fresh bright mandarin orange balanced calmly on top of his head"
)

NUOMI_DESC = (
    "Nuomi, an anthropomorphic tiny ultra-fluffy snow-white Pomeranian puppy standing upright on two short legs, "
    "cloud-like round fluffy white fur, big glossy dark-brown sparkling eyes, tiny black button nose, soft rosy cheeks, "
    "perky triangular white ears and fluffy curled tail, joyful expressive lively energy, "
    "wearing a soft blush-pink knitted mini neck scarf and a tiny butter-yellow crossbody satchel bag with a small white daisy charm"
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate 3D character bible for Pupu & Nuomi.")
    parser.add_argument("--force", action="store_true", help="Regenerate even if files already exist.")
    args = parser.parse_args()

    IP_DIR.mkdir(parents=True, exist_ok=True)
    tracker = BudgetTracker(max_cost_cny=5.0)

    pupu_ref = IP_DIR / "pupu_ref.png"
    nuomi_ref = IP_DIR / "nuomi_ref.png"
    duo_room_ref = IP_DIR / "duo_room_ref.png"
    duo_avatar = IP_DIR / "duo_avatar.png"

    if args.force or not pupu_ref.exists():
        print("[1/4] Generating pupu_ref.png ...")
        res = generate_image(
            prompt=(
                f"3D character design turnaround sheet showing three consistent full-body views (front view, 3/4 view, side profile view) "
                f"of {PUPU_DESC}. Clean solid warm cream studio background (#FFF7E6), even soft studio lighting, "
                f"exact same outfit and proportions across all three poses. {STYLE_CORE}"
            ),
            out_path=pupu_ref,
            size="2048x1152",
            tracker=tracker,
            label="pupu_ref",
        )
        print("  OK:", res)

    if args.force or not nuomi_ref.exists():
        print("[2/4] Generating nuomi_ref.png ...")
        res = generate_image(
            prompt=(
                f"3D character design turnaround sheet showing three consistent full-body views (front view, 3/4 view, side profile view) "
                f"of {NUOMI_DESC}. Clean solid warm cream studio background (#FFF7E6), even soft studio lighting, "
                f"exact same outfit and proportions across all three poses. {STYLE_CORE}"
            ),
            out_path=nuomi_ref,
            size="2048x1152",
            tracker=tracker,
            label="nuomi_ref",
        )
        print("  OK:", res)

    if args.force or not duo_room_ref.exists():
        print("[3/4] Generating duo_room_ref.png (using both character refs) ...")
        res = generate_image(
            prompt=(
                f"Vertical 9:16 3D animated film still featuring the two exact characters from the reference sheets together "
                f"in their cozy sunlit modern Chinese apartment living room: on the left stands {PUPU_DESC}, holding a warm ceramic mug calmly; "
                f"on the right stands the slightly shorter {NUOMI_DESC}, excitedly holding up a cute cardboard shopping parcel with starry eyes. "
                f"Warm wooden floor, cream fabric sofa, potted monstera plant, soft golden morning sunlight through sheer curtains, "
                f"cinematic shallow depth of field. Keep both characters' exact fur, face, orange on head, hoodie, pink scarf, and yellow bag consistent with the reference images. {STYLE_CORE}"
            ),
            out_path=duo_room_ref,
            ref_images=[pupu_ref, nuomi_ref],
            size="1440x2560",
            tracker=tracker,
            label="duo_room_ref",
        )
        print("  OK:", res)

    if args.force or not duo_avatar.exists():
        print("[4/4] Generating duo_avatar.png (1:1 unified brand avatar) ...")
        res = generate_image(
            prompt=(
                f"Square 1:1 adorable 3D animated profile avatar close-up portrait of the two exact characters from the reference sheets "
                f"cheek-to-cheek smiling at the camera: on the left is the calm chubby brown capybara Pupu wearing his oatmeal hoodie with a tiny mandarin orange on his head; "
                f"leaning happily next to him on the right is the smaller fluffy snow-white Pomeranian Nuomi wearing her blush-pink mini scarf and yellow bag strap. "
                f"Centered composition with generous breathing room for circular avatar cropping, warm creamy butter-yellow pastel backdrop (#FFE49E), "
                f"soft rim light, joyful cozy best-friends energy, super high recognizability at small icon size. {STYLE_CORE}"
            ),
            out_path=duo_avatar,
            ref_images=[pupu_ref, nuomi_ref],
            size="2048x2048",
            tracker=tracker,
            label="duo_avatar",
        )
        print("  OK:", res)

    tracker.save(IP_DIR / "bible_cost.json")
    print(f"\nCharacter bible complete! Total cost: ¥{tracker.spent_cny:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
