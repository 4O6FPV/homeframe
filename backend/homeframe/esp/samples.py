"""Made-up rooms for ESPHome's own checker and the tests: every board with a
full room, a bare one, long and non-English names, a house in Arabic, a house
whose rooms are named in Chinese and Japanese, Hebrew, Arabic and Korean names
in an English house, and a house without Home Assistant.

    python -m homeframe.esp.samples <directory>

writes one config per case and a `secrets.yaml` beside them, which
scripts/esphome-check.sh hands to `esphome config`. Nothing here is anybody's
house: the entity names are invented.
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path

from homeframe.esp.boards import BOARDS
from homeframe.esp.config import (
    Climate,
    Controls,
    Light,
    Media,
    Palette,
    Scene,
    Spec,
    api_secret_name,
    config_yaml,
    secret_name,
)
from homeframe.esp.text import ScreenWords

SERVER = "http://192.0.2.10:8080"

FULL = Controls(
    lights=(
        Light("light.living_room_ceiling", "Ceiling"),
        Light("light.living_room_lamp", "Lamp"),
        Light("light.living_room_shelf", "Shelf"),
        Light("light.living_room_corner", "Corner"),
        Light("light.living_room_desk", "Desk"),
    ),
    scenes=(
        Scene("scene.living_room_movie", "Movie"),
        Scene("scene.living_room_bright", "Bright"),
        Scene("scene.living_room_relax", "Relax"),
        Scene("scene.living_room_dinner", "Dinner"),
    ),
    climate=Climate("climate.living_room", "Heat", step=0.5, low=7, high=30),
    media=Media("media_player.living_room", "Speaker"),
)

LONG = Controls(
    lights=(
        Light("light.study", "The reading lamp behind the armchair by the window"),
        Light("light.study_2", "Übergroße Deckenleuchte im Arbeitszimmer"),
    ),
    scenes=(Scene("scene.study_focus", "Крепкий кофе и работа"),),
    climate=Climate("climate.study", "Θερμοστάτης", step=1, low=45, high=95),
)

ARABIC = Controls(
    lights=(
        Light("light.majlis_ceiling", "الثريا"),
        Light("light.majlis_lamp", "مصباح القراءة"),
        Light("light.majlis_shelf", "إضاءة الرف"),
    ),
    scenes=(
        Scene("scene.majlis_guests", "استقبال الضيوف"),
        Scene("scene.majlis_night", "ليلة هادئة"),
    ),
    climate=Climate("climate.majlis", "المكيّف", step=0.5, low=16, high=30),
    media=Media("media_player.majlis", "مكبر الصوت"),
)

CJK_NAMES = Controls(
    lights=(
        Light("light.keting_ceiling", "客厅吊灯"),
        Light("light.keting_floor", "フロアランプ"),
        Light("light.keting_desk", "書斎の照明"),
    ),
    scenes=(Scene("scene.keting_movie", "电影模式"), Scene("scene.keting_morning", "おはよう")),
    climate=Climate("climate.keting", "空调", step=1, low=16, high=30),
    media=Media("media_player.keting", "音响"),
)

CHINESE = Controls(
    lights=(
        Light("light.keting_ceiling", "客厅吊灯"),
        Light("light.keting_floor", "落地灯"),
        Light("light.keting_desk", "书桌灯"),
    ),
    scenes=(Scene("scene.keting_movie", "电影模式"), Scene("scene.keting_morning", "早安")),
    climate=Climate("climate.keting", "空调", step=1, low=16, high=30),
    media=Media("media_player.keting", "音响"),
)

JAPANESE = Controls(
    lights=(
        Light("light.ribingu_ceiling", "シーリングライト"),
        Light("light.ribingu_floor", "フロアランプ"),
        Light("light.ribingu_desk", "書斎の照明"),
    ),
    scenes=(Scene("scene.ribingu_movie", "映画"), Scene("scene.ribingu_morning", "おはよう")),
    climate=Climate("climate.ribingu", "エアコン", step=1, low=16, high=30),
    media=Media("media_player.ribingu", "スピーカー"),
)

MIXED_NAMES = Controls(
    lights=(
        Light("light.den_lamp", "מנורת קריאה"),
        Light("light.den_ceiling", "ضوء السقف"),
        Light("light.den_desk", "책상 조명"),
    ),
    scenes=(Scene("scene.den_movie", "Movie"),),
)

CASES: dict[str, tuple[str, Controls, bool, bool]] = {
    # name: (the room, its controls, Home Assistant, a 12-hour clock)
    "full": ("Living room", FULL, True, True),
    "one-light": ("Hall", Controls(lights=(Light("light.hall", "Hall"),)), True, False),
    "no-lights": ("Garage", Controls(scenes=(Scene("scene.garage_away", "Away"),),
                                     media=Media("media_player.garage", "Radio")), True, True),
    "nothing": ("Attic", Controls(), True, False),
    "long-names": ("Arbeitszimmer", LONG, True, False),
    "standalone": ("Kitchen", FULL, False, True),
    "arabic": ("المجلس", ARABIC, True, True),
    "cjk": ("客厅", CJK_NAMES, True, False),
    "zh": ("客厅", CHINESE, True, True),
    "ja": ("リビング", JAPANESE, True, True),
    "mixed-names": ("חדר עבודה", MIXED_NAMES, True, True),
}

#: The words of a house in Arabic, as the server says them (esp/state.py
#: `screen_words("ar-EG")`; a test holds the two the same). Everything else
#: is an English house.
GLYPHS_ZH = (
    "一三上下乐二云五今低供光六冰午四在场多大天夹局常异报日明星景晴暖暴月期气灯现电"
    "警部雨雪雷雹雾音风高"
)
GLYPHS_JA = (
    "々ぞみりれシンー今低前午告土大常強後房日明時晴暖曇曜最月木楽気水火照異警象金雨雪"
    "雷雹霧音風高"
)
ARABIC_WORDS = ScreenWords(
    locale="ar-EG-u-nu-latn", indic=True,
    lights="الأضواء", light="ضوء {number}", scene="مشهد {number}",
    heat="التدفئة", music="الموسيقى", am="ص", pm="م",
)
#: A house in Simplified Chinese and one in Japanese (machine-translated words,
#: eink/words.py): `screen_words("zh-CN")` and `screen_words("ja-JP")`, with the
#: characters the server may send them (`screen_glyphs`); a test holds them the same.
ZH_WORDS = ScreenWords(
    locale="zh-CN", lights="灯光", light="灯 {number}", scene="场景 {number}",
    heat="供暖", music="音乐", am="上午", pm="下午",
    glyphs=GLYPHS_ZH,
)
JA_WORDS = ScreenWords(
    locale="ja-JP", lights="照明", light="照明 {number}", scene="シーン {number}",
    heat="暖房", music="音楽", am="午前", pm="午後",
    glyphs=GLYPHS_JA,
)
WORDS = {"arabic": ARABIC_WORDS, "zh": ZH_WORDS, "ja": JA_WORDS}

LIGHT_THEME = Palette(bg=0xF6F3EC, surface=0xE7E1D4, text=0x1D1B16, dim=0x6B665B,
                      accent=0x2F6F4F, accent_ink=0xFFFFFF, radius=4)


#: The bytes 1 to 32 in base64: well formed, and nobody's.
SAMPLE_API = base64.b64encode(bytes(range(1, 33))).decode()


def samples() -> dict[str, Spec]:
    out = {}
    for board in BOARDS:
        for case, (room, controls, with_ha, hour12) in CASES.items():
            screen_id = f"{case}-{board.replace('_', '-')}"
            out[screen_id] = Spec(
                id=screen_id, name=f"{room} screen", model=board, server=SERVER, room=room,
                hour12=hour12, home_assistant=with_ha, controls=controls,
                palette=LIGHT_THEME if case == "one-light" else Palette(), version="0.0.0",
                timezone="America/Chicago" if case in ("one-light", "standalone") else None,
                words=WORDS.get(case, ScreenWords()),
            )
    # The same full room, mounted upside down, on every board.
    for board in BOARDS:
        screen_id = f"mounted-{board.replace('_', '-')}"
        out[screen_id] = Spec(
            id=screen_id, name="Living room screen", model=board, server=SERVER,
            room="Living room", controls=FULL, version="0.0.0", rotation=180,
        )
    return out


def write(directory: Path) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    secrets = ['wifi_ssid: "example"', 'wifi_password: "example-password"',
               'homeframe_ota_password: "example-ota"']
    written = []
    for screen_id, spec in samples().items():
        path = directory / f"{screen_id}.yaml"
        path.write_text(config_yaml(spec), encoding="utf-8")
        written.append(path)
        secrets.append(f'{secret_name(screen_id)}: "hfs_example"')
        secrets.append(f'{api_secret_name(screen_id)}: "{SAMPLE_API}"')
    (directory / "secrets.yaml").write_text("\n".join(secrets) + "\n", encoding="utf-8")
    return written


if __name__ == "__main__":
    for made in write(Path(sys.argv[1] if len(sys.argv) > 1 else "esphome-samples")):
        print(made)
