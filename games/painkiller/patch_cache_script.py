#!/usr/bin/env python3
"""Guard Painkiller 1.64 data and set OGU2 control defaults."""
from pathlib import Path
import sys


def patch(path, replacements):
    data = path.read_bytes()
    changed = False
    for old, new in replacements:
        if new in data:
            continue
        if data.count(old) != 1:
            raise SystemExit(f'{path}: unexpected script revision or patch context')
        data = data.replace(old, new, 1)
        changed = True
    if changed:
        path.write_bytes(data)


def patch_any(path, old_values, new_value):
    """Replace one known default, accepting either the source or old OGU2 value."""
    data = path.read_bytes()
    if new_value in data:
        return
    found = [old for old in old_values if data.count(old) == 1]
    if len(found) != 1:
        raise SystemExit(f'{path}: unexpected script revision or patch context')
    path.write_bytes(data.replace(found[0], new_value, 1))


game = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('.')
cache = game / 'data/LScripts/Main/Cache.lua'
patch(cache, [(b"""        local i1 = string.find(anims[i],'.',1,true)\r\n        local i2 = string.find(anims[i],'.',i1+1,true)\r\n        if i2 then\r\n            anims[i] = string.sub(anims[i],i1+1,i2-1)\r\n            local  loop = false\r\n            if string.find(anims[i],\"idle\") or string.find(anims[i],\"walk\") or string.find(anims[i],\"run\") then\r\n                loop = true\r\n            end\r\n            local anm = MDL.LoadAnim(mdl,anims[i],loop)\r\n            if loop then\r\n                --Log(\"  \"..anims[i]..\":\"..anm..\":looped\\n\")\r\n                if CacheLog then Game:Print(\"  \"..anims[i]..\":\"..anm..\":looped\") end\r\n            else\r\n                --Log(\"  \"..anims[i]..\":\"..anm..\":normal\\n\")\r\n                if CacheLog then Game:Print(\"  \"..anims[i]..\":\"..anm..\":normal\") end\r\n            end\r\n        end\r\n""",
               b"""        local i1 = string.find(anims[i],'.',1,true)\r\n        if i1 then\r\n            local i2 = string.find(anims[i],'.',i1+1,true)\r\n            if i2 then\r\n                anims[i] = string.sub(anims[i],i1+1,i2-1)\r\n                local  loop = false\r\n                if string.find(anims[i],\"idle\") or string.find(anims[i],\"walk\") or string.find(anims[i],\"run\") then\r\n                    loop = true\r\n                end\r\n                local anm = MDL.LoadAnim(mdl,anims[i],loop)\r\n                if loop then\r\n                    --Log(\"  \"..anims[i]..\":\"..anm..\":looped\\n\")\r\n                    if CacheLog then Game:Print(\"  \"..anims[i]..\":\"..anm..\":looped\") end\r\n                else\r\n                    --Log(\"  \"..anims[i]..\":\"..anm..\":normal\\n\")\r\n                    if CacheLog then Game:Print(\"  \"..anims[i]..\":\"..anm..\":normal\") end\r\n                end\r\n            end\r\n        end\r\n""")])

player = game / 'data/LScripts/Classes/CPlayer.lua'
patch(player, [(b"""                CAcousticEnv:Snd2D(ae.Player._GroundName..snd)\r\n                if ae.Player.Spurs then""",
                b"""                if ae and ae.Player and ae.Player._GroundName then\r\n                    CAcousticEnv:Snd2D(ae.Player._GroundName..snd)\r\n                end\r\n                if ae and ae.Player and ae.Player.Spurs then""")])


cfg = game / 'data/LScripts/Main/Cfg.lua'
patch(cfg, [
    (b'    KeyPrimaryNextWeapon = "Mouse Wheel Forward",\r\n',
     b'    KeyPrimaryNextWeapon = "M",\r\n'),
    (b'    KeyPrimaryPreviousWeapon = "Mouse Wheel Back",\r\n',
     b'    KeyPrimaryPreviousWeapon = "N",\r\n'),
])
patch_any(cfg, [
    b"    MouseSensitivity = 40,\r\n",
    b"    MouseSensitivity = 100,\r\n",  # older OGU2 default
], b"    MouseSensitivity = 39,\r\n")
