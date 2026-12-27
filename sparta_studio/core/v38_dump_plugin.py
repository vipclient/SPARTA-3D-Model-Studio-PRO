"""Measuring plugin for the precache counter: source text and the build for AMX Mod X 1.9 / 1.10 with ReAPI."""

from __future__ import annotations

import base64
from pathlib import Path

NAME = "sparta_precache_dump"

SMA = r"""// SPARTA 3D Model Studio PRO: замер занятых мест precache.
// Поставьте эту строку ПЕРВОЙ в plugins.ini, смените карту и заберите файлы из addons/amxmodx/data/sparta_precache/.
// После замера строку можно убрать: на игру плагин не влияет.
#include <amxmodx>
#include <reapi>

new const DIR[] = "addons/amxmodx/data/sparta_precache";

new Array:g_aLines;

public plugin_precache()
{
	g_aLines = ArrayCreate(160, 256);

	RegisterHookChain(RH_PF_precache_model_I, "OnModel", true);
	RegisterHookChain(RH_PF_precache_sound_I, "OnSound", true);
	RegisterHookChain(RH_PF_precache_generic_I, "OnGeneric", true);
}

public plugin_init()
	register_plugin("SPARTA Precache Dump", "1.0", "SPARTA");

public OnModel(const szPath[])
	AddLine('M', GetHookChainReturn(ATYPE_INTEGER), szPath);

public OnSound(const szPath[])
	AddLine('S', GetHookChainReturn(ATYPE_INTEGER), szPath);

public OnGeneric(const szPath[])
	AddLine('G', GetHookChainReturn(ATYPE_INTEGER), szPath);

AddLine(iKind, iIndex, const szPath[])
{
	new szLine[160];
	formatex(szLine, charsmax(szLine), "%c %d %s", iKind, iIndex, szPath);
	ArrayPushString(g_aLines, szLine);
}

public plugin_cfg()
	set_task(3.0, "Save");

public Save()
{
	new szMap[64], szFile[160], szLine[160];
	get_mapname(szMap, charsmax(szMap));

	if (!dir_exists(DIR))
		mkdir(DIR);

	formatex(szFile, charsmax(szFile), "%s/%s.txt", DIR, szMap);
	new hFile = fopen(szFile, "wt");

	if (!hFile)
	{
		log_amx("Can not write %s", szFile);
		return;
	}

	fprintf(hFile, "SPARTA_PRECACHE 1 %s^n", szMap);

	for (new i = 0, iSize = ArraySize(g_aLines); i < iSize; i++)
	{
		ArrayGetString(g_aLines, i, szLine, charsmax(szLine));
		fprintf(hFile, "%s^n", szLine);
	}

	new szPlugin[64], szName[4], szStatus[16];

	for (new i = 0, iCount = get_pluginsnum(); i < iCount; i++)
	{
		get_plugin(i, szPlugin, charsmax(szPlugin), szName, charsmax(szName), szName, charsmax(szName), szName, charsmax(szName), szStatus, charsmax(szStatus));
		fprintf(hFile, "P %s %s^n", szStatus, szPlugin);
	}

	fprintf(hFile, "END^n");
	fclose(hFile);
	log_amx("Precache list saved: %s", szFile);
}
"""

_AMXX = """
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
"""


def save_plugin(folder: str | Path) -> list[Path]:
    """Write the .amxx and its source next to each other."""
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    amxx, sma = out / f"{NAME}.amxx", out / f"{NAME}.sma"
    amxx.write_bytes(base64.b64decode(_AMXX))
    sma.write_text(SMA, encoding="utf-8")
    return [amxx, sma]
