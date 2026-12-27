#!/usr/bin/env python3
"""Собирает SkyObby.rbxlx — место, которое открывается в Roblox Studio."""

from __future__ import annotations

import html
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
OUT = ROOT / "SkyObby.rbxlx"

MATERIAL = {
    "SmoothPlastic": 272,
    "Neon": 288,
    "Grass": 1280,
}


class Place:
    def __init__(self) -> None:
        self._n = 0

    def ref(self) -> str:
        self._n += 1
        return f"RBX{self._n}"

    def color_u8(self, rgb: tuple[int, int, int]) -> int:
        r, g, b = rgb
        return 0xFF000000 | (r << 16) | (g << 8) | b

    def cframe(self, x: float, y: float, z: float) -> str:
        return (
            "<CoordinateFrame name=\"CFrame\">"
            f"<X>{x}</X><Y>{y}</Y><Z>{z}</Z>"
            "<R00>1</R00><R01>0</R01><R02>0</R02>"
            "<R10>0</R10><R11>1</R11><R12>0</R12>"
            "<R20>0</R20><R21>0</R21><R22>1</R22>"
            "</CoordinateFrame>"
        )

    def vec3(self, name: str, x: float, y: float, z: float) -> str:
        return (
            f"<Vector3 name=\"{name}\">"
            f"<X>{x}</X><Y>{y}</Y><Z>{z}</Z>"
            "</Vector3>"
        )

    def part_props(
        self,
        name: str,
        pos: tuple[float, float, float],
        size: tuple[float, float, float],
        color: tuple[int, int, int],
        *,
        material: str = "SmoothPlastic",
        anchored: bool = True,
        can_collide: bool = True,
        transparency: float = 0,
        extra: str = "",
    ) -> str:
        x, y, z = pos
        sx, sy, sz = size
        return (
            f"<string name=\"Name\">{html.escape(name)}</string>"
            f"<bool name=\"Anchored\">{str(anchored).lower()}</bool>"
            f"<bool name=\"CanCollide\">{str(can_collide).lower()}</bool>"
            f"<Color3uint8 name=\"Color3uint8\">{self.color_u8(color)}</Color3uint8>"
            f"{self.cframe(x, y, z)}"
            f"<token name=\"Material\">{MATERIAL[material]}</token>"
            f"{self.vec3('size', sx, sy, sz)}"
            f"<float name=\"Transparency\">{transparency}</float>"
            f"<token name=\"shape\">1</token>"
            f"{extra}"
        )

    def item(self, class_name: str, props: str, children: str = "") -> str:
        return (
            f"<Item class=\"{class_name}\" referent=\"{self.ref()}\">"
            f"<Properties>{props}</Properties>"
            f"{children}"
            "</Item>"
        )

    def part(self, *args, children: str = "", class_name: str = "Part", **kwargs) -> str:
        return self.item(class_name, self.part_props(*args, **kwargs), children)

    def value(self, class_name: str, name: str, xml_value: str) -> str:
        return self.item(
            class_name,
            f"<string name=\"Name\">{html.escape(name)}</string>{xml_value}",
        )

    def folder(self, name: str, children: str) -> str:
        return self.item("Folder", f"<string name=\"Name\">{html.escape(name)}</string>", children)

    def script(self, class_name: str, name: str, source: str, run_context: int | None = None) -> str:
        source = source.replace("]]>", "]]]]><![CDATA[>")
        props = (
            f"<string name=\"Name\">{html.escape(name)}</string>"
            f"<ProtectedString name=\"Source\"><![CDATA[{source}]]></ProtectedString>"
        )
        if run_context is not None:
            props += f"<token name=\"RunContext\">{run_context}</token>"
        return self.item(class_name, props)


def platform(place: Place, name: str, x: float, z: float, sx: float, sz: float, color: tuple[int, int, int], y: float = 9) -> str:
    return place.part(name, (x, y, z), (sx, 2, sz), color)


def build() -> str:
    place = Place()
    server_src = (SRC / "ObbyServer.server.lua").read_text(encoding="utf-8")
    client_src = (SRC / "ObbyClient.client.lua").read_text(encoding="utf-8")

    grass = (86, 168, 92)
    stone = (214, 196, 150)
    sand = (232, 206, 122)
    ice = (150, 206, 230)
    dusk = (168, 132, 214)
    gold = (240, 196, 64)
    lava = (220, 48, 42)

    course = []
    course.append(platform(place, "StartIsland", 0, 0, 24, 24, grass))
    course.append(platform(place, "Step1", 0, 20, 8, 8, stone))
    course.append(platform(place, "Step2", 6, 32, 8, 8, stone))
    course.append(platform(place, "Step3", 0, 44, 8, 8, stone))
    course.append(platform(place, "Beam1", 0, 58, 3, 14, sand))
    course.append(platform(place, "Beam2", 0, 74, 3, 12, sand, y=10))
    course.append(platform(place, "Bridge", 0, 88, 8, 8, stone))
    course.append(platform(place, "LavaSafe1", -6, 100, 7, 7, stone))
    course.append(platform(place, "LavaSafe2", 6, 112, 7, 7, stone))
    course.append(platform(place, "LavaSafe3", -4, 124, 7, 7, stone))
    course.append(platform(place, "MoverStart", 0, 136, 10, 8, ice))
    course.append(platform(place, "MoverLanding", 0, 164, 12, 12, ice))
    course.append(platform(place, "FadeLanding", 0, 214, 12, 10, dusk))
    course.append(platform(place, "SpinFloor", 0, 232, 14, 20, stone))
    course.append(platform(place, "SpinLanding", 0, 252, 16, 16, stone))
    course.append(platform(place, "Climb1", 0, 268, 8, 8, ice, y=11))
    course.append(platform(place, "Climb2", 0, 280, 8, 8, ice, y=13))
    course.append(platform(place, "Climb3", 0, 292, 8, 8, ice, y=15))
    course.append(platform(place, "FinishIsland", 0, 310, 20, 20, gold, y=15))

    checkpoints = []
    checkpoint_specs = [
        (0, 0, 0, 10.6, grass),
        (1, 0, 44, 10.6, stone),
        (2, 0, 74, 11.6, sand),
        (3, -4, 124, 10.6, stone),
        (4, 0, 164, 10.6, ice),
        (5, 0, 214, 10.6, dusk),
        (6, 0, 256, 10.6, stone),
        (7, 0, 304, 16.6, gold),
    ]
    for stage, x, z, y, color in checkpoint_specs:
        extra = (
            "<bool name=\"Neutral\">true</bool>"
            "<bool name=\"Enabled\">true</bool>"
            "<float name=\"Duration\">0</float>"
            "<float name=\"Transparency\">0.15</float>"
        )
        child = place.value("IntValue", "Stage", f"<int64 name=\"Value\">{stage}</int64>")
        checkpoints.append(
            place.part(
                f"Checkpoint{stage}",
                (x, y, z),
                (6, 1, 6),
                (70, 160, 255),
                material="Neon",
                extra=extra,
                children=child,
                class_name="SpawnLocation",
            )
        )

    hazards = [
        place.part("Lava1", (0, 8.4, 106), (16, 1, 4), lava, material="Neon"),
        place.part("Lava2", (1, 8.4, 118), (16, 1, 4), lava, material="Neon"),
        place.part("LavaEdge", (0, 6.6, 112), (28, 1, 28), (160, 28, 24), material="Neon", transparency=0.35),
    ]

    movers = [
        place.part(
            "Mover1",
            (0, 9, 150),
            (8, 2, 8),
            (90, 210, 230),
            material="Neon",
            children=(
                place.value("NumberValue", "Amplitude", "<double name=\"Value\">11</double>")
                + place.value("NumberValue", "Period", "<double name=\"Value\">3.6</double>")
            ),
        )
    ]

    faders = []
    for i, z in enumerate((178, 186, 194, 202)):
        faders.append(
            place.part(
                f"Fade{i + 1}",
                (0 if i % 2 == 0 else 4, 9, z),
                (6, 2, 6),
                (186, 140, 230),
                children=place.value("NumberValue", "Phase", f"<double name=\"Value\">{i * 0.7}</double>"),
            )
        )

    spinners = [
        place.part(
            "Spinner1",
            (0, 12, 228),
            (12, 1.2, 1.4),
            lava,
            material="Neon",
            children=place.value("NumberValue", "Speed", "<double name=\"Value\">1.6</double>"),
        ),
        place.part(
            "Spinner2",
            (0, 12, 236),
            (12, 1.2, 1.4),
            lava,
            material="Neon",
            children=place.value("NumberValue", "Speed", "<double name=\"Value\">-2.1</double>"),
        ),
    ]

    finish = place.part("Finish", (0, 16.6, 316), (10, 1, 10), gold, material="Neon")

    map_children = (
        place.folder("Course", "".join(course))
        + place.folder("Checkpoints", "".join(checkpoints))
        + place.folder("Hazards", "".join(hazards))
        + place.folder("Movers", "".join(movers))
        + place.folder("Faders", "".join(faders))
        + place.folder("Spinners", "".join(spinners))
        + finish
    )

    workspace = place.item(
        "Workspace",
        "<string name=\"Name\">Workspace</string>"
        "<float name=\"FallenPartsDestroyHeight\">-40</float>",
        place.folder("SkyObby", map_children),
    )

    lighting = place.item(
        "Lighting",
        "<string name=\"Name\">Lighting</string>"
        "<float name=\"Brightness\">2.4</float>"
        "<float name=\"ClockTime\">14.5</float>"
        "<bool name=\"GlobalShadows\">true</bool>"
        "<token name=\"Technology\">3</token>"
        "<Color3 name=\"Ambient\"><R>0.35</R><G>0.38</G><B>0.45</B></Color3>",
    )

    remotes = place.folder(
        "ObbyRemotes",
        place.item("RemoteEvent", "<string name=\"Name\">Notify</string>")
        + place.item("RemoteEvent", "<string name=\"Name\">Restart</string>"),
    )
    replicated = place.item(
        "ReplicatedStorage",
        "<string name=\"Name\">ReplicatedStorage</string>",
        remotes,
    )
    server_scripts = place.item(
        "ServerScriptService",
        "<string name=\"Name\">ServerScriptService</string>",
        place.script("Script", "ObbyServer", server_src, run_context=0),
    )
    starter_player = place.item(
        "StarterPlayer",
        "<string name=\"Name\">StarterPlayer</string>",
        place.item(
            "StarterPlayerScripts",
            "<string name=\"Name\">StarterPlayerScripts</string>",
            place.script("LocalScript", "ObbyClient", client_src),
        ),
    )

    return (
        "<roblox xmlns:xmime=\"http://www.w3.org/2005/05/xmlmime\" "
        "xmlns:xsi=\"http://www.w3.org/2001/XMLSchema-instance\" "
        "xsi:noNamespaceSchemaLocation=\"http://www.roblox.com/roblox.xsd\" "
        "version=\"4\">"
        + lighting
        + replicated
        + server_scripts
        + starter_player
        + workspace
        + "</roblox>\n"
    )


def main() -> None:
    OUT.write_text(build(), encoding="utf-8")
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
