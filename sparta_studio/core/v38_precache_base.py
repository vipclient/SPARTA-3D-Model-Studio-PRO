"""Models and sounds the game library precaches on every map, measured on ReHLDS + ReGameDLL without plugins."""

from __future__ import annotations

_MODELS = (
    ("models", """
        agibs.mdl grenade.mdl hgibs.mdl p_ak47.mdl p_aug.mdl p_awp.mdl p_c4.mdl p_deagle.mdl p_elite.mdl p_famas.mdl
        p_fiveseven.mdl p_flashbang.mdl p_g3sg1.mdl p_galil.mdl p_glock18.mdl p_hegrenade.mdl p_knife.mdl p_m249.mdl
        p_m3.mdl p_m4a1.mdl p_mac10.mdl p_mp5.mdl p_p228.mdl p_p90.mdl p_scout.mdl p_sg550.mdl p_sg552.mdl p_shield.mdl
        p_smokegrenade.mdl p_tmp.mdl p_ump45.mdl p_usp.mdl p_xm1014.mdl player.mdl pshell.mdl rshell.mdl rshell_big.mdl
        shotgunshell.mdl v_ak47.mdl v_aug.mdl v_awp.mdl v_c4.mdl v_deagle.mdl v_elite.mdl v_famas.mdl v_fiveseven.mdl
        v_flashbang.mdl v_g3sg1.mdl v_galil.mdl v_glock18.mdl v_hegrenade.mdl v_knife.mdl v_m249.mdl v_m3.mdl v_m4a1.mdl
        v_mac10.mdl v_mp5.mdl v_p228.mdl v_p90.mdl v_scout.mdl v_sg550.mdl v_sg552.mdl v_smokegrenade.mdl v_tmp.mdl
        v_ump45.mdl v_usp.mdl v_xm1014.mdl w_9mmclip.mdl w_ak47.mdl w_antidote.mdl w_assault.mdl w_aug.mdl w_awp.mdl
        w_backpack.mdl w_battery.mdl w_c4.mdl w_deagle.mdl w_elite.mdl w_famas.mdl w_fiveseven.mdl w_flashbang.mdl
        w_g3sg1.mdl w_galil.mdl w_glock18.mdl w_hegrenade.mdl w_kevlar.mdl w_knife.mdl w_longjump.mdl w_m249.mdl w_m3.mdl
        w_m4a1.mdl w_mac10.mdl w_mp5.mdl w_p228.mdl w_p90.mdl w_scout.mdl w_security.mdl w_sg550.mdl w_sg552.mdl
        w_shield.mdl w_shotbox.mdl w_smokegrenade.mdl w_thighpack.mdl w_tmp.mdl w_ump45.mdl w_usp.mdl w_weaponbox.mdl
        w_xm1014.mdl"""),
    ("models/player/arctic", """
        arctic.mdl"""),
    ("models/player/gign", """
        gign.mdl"""),
    ("models/player/gsg9", """
        gsg9.mdl"""),
    ("models/player/guerilla", """
        guerilla.mdl"""),
    ("models/player/leet", """
        leet.mdl"""),
    ("models/player/sas", """
        sas.mdl"""),
    ("models/player/terror", """
        terror.mdl"""),
    ("models/player/urban", """
        urban.mdl"""),
    ("models/player/vip", """
        vip.mdl"""),
    ("models/shield", """
        p_shield_deagle.mdl p_shield_fiveseven.mdl p_shield_flashbang.mdl p_shield_glock18.mdl p_shield_hegrenade.mdl
        p_shield_knife.mdl p_shield_p228.mdl p_shield_smokegrenade.mdl p_shield_usp.mdl v_shield_deagle.mdl
        v_shield_fiveseven.mdl v_shield_flashbang.mdl v_shield_glock18.mdl v_shield_hegrenade.mdl v_shield_knife.mdl
        v_shield_p228.mdl v_shield_smokegrenade.mdl v_shield_usp.mdl"""),
    ("sprites", """
        b-tele1.spr black_smoke1.spr black_smoke2.spr black_smoke3.spr black_smoke4.spr blood.spr bloodspray.spr bubble.spr
        c-tele1.spr eexplo.spr explode1.spr fast_wallpuff1.spr fexplo.spr fexplo1.spr gas_puff_01.spr laserbeam.spr
        laserdot.spr ledglow.spr pistol_smoke1.spr pistol_smoke2.spr radio.spr rifle_smoke1.spr rifle_smoke2.spr
        rifle_smoke3.spr shadow_circle.spr smokepuff.spr steam1.spr voiceicon.spr wall_puff1.spr wall_puff2.spr
        wall_puff3.spr wall_puff4.spr WXplo1.spr zerogxplode.spr"""),
)

_SOUNDS = (
    ("buttons", """
        spark5.wav spark6.wav"""),
    ("common", """
        bodydrop3.wav bodydrop4.wav bodysplat.wav npc_step1.wav npc_step2.wav npc_step3.wav npc_step4.wav null.wav
        wpn_denyselect.wav wpn_hudoff.wav wpn_hudon.wav wpn_moveselect.wav wpn_select.wav"""),
    ("debris", """
        glass1.wav glass2.wav glass3.wav wood1.wav wood2.wav wood3.wav"""),
    ("items", """
        9mmclip1.wav ammopickup2.wav equip_nvg.wav flashlight1.wav gunpickup2.wav kevlar.wav nvg_off.wav nvg_on.wav
        suitchargeok1.wav tr_kevlar.wav weapondrop1.wav"""),
    ("plats", """
        train_use1.wav vehicle_ignition.wav"""),
    ("player", """
        bhit_flesh-1.wav bhit_flesh-2.wav bhit_flesh-3.wav bhit_helmet-1.wav bhit_kevlar-1.wav death6.wav die1.wav die2.wav
        die3.wav geiger1.wav geiger2.wav geiger3.wav geiger4.wav geiger5.wav geiger6.wav headshot1.wav headshot2.wav
        headshot3.wav pl_die1.wav pl_dirt1.wav pl_dirt2.wav pl_dirt3.wav pl_dirt4.wav pl_duct1.wav pl_duct2.wav pl_duct3.wav
        pl_duct4.wav pl_fallpain2.wav pl_fallpain3.wav pl_grate1.wav pl_grate2.wav pl_grate3.wav pl_grate4.wav
        pl_ladder1.wav pl_ladder2.wav pl_ladder3.wav pl_ladder4.wav pl_metal1.wav pl_metal2.wav pl_metal3.wav pl_metal4.wav
        pl_pain2.wav pl_pain4.wav pl_pain5.wav pl_pain6.wav pl_pain7.wav pl_shot1.wav pl_slosh1.wav pl_slosh2.wav
        pl_slosh3.wav pl_slosh4.wav pl_snow1.wav pl_snow2.wav pl_snow3.wav pl_snow4.wav pl_snow5.wav pl_snow6.wav
        pl_step1.wav pl_step2.wav pl_step3.wav pl_step4.wav pl_swim1.wav pl_swim2.wav pl_swim3.wav pl_swim4.wav pl_tile1.wav
        pl_tile2.wav pl_tile3.wav pl_tile4.wav pl_tile5.wav pl_wade1.wav pl_wade2.wav pl_wade3.wav pl_wade4.wav sprayer.wav"""),
    ("radio", """
        com_go.wav letsgo.wav locknload.wav moveout.wav rescued.wav rounddraw.wav"""),
    ("weapons", """
        357_cock1.wav ak47-1.wav ak47-2.wav ak47_boltpull.wav ak47_clipin.wav ak47_clipout.wav aug-1.wav aug_boltpull.wav
        aug_boltslap.wav aug_clipin.wav aug_clipout.wav aug_forearm.wav awp1.wav awp_clipin.wav awp_clipout.wav
        awp_deploy.wav boltdown.wav boltpull1.wav boltup.wav bullet_hit1.wav bullet_hit2.wav c4_beep1.wav c4_beep2.wav
        c4_beep3.wav c4_beep4.wav c4_beep5.wav c4_click.wav c4_disarm.wav c4_disarmed.wav c4_explode1.wav c4_plant.wav
        clipin1.wav clipout1.wav de_clipin.wav de_clipout.wav de_deploy.wav deagle-1.wav deagle-2.wav debris1.wav
        debris2.wav debris3.wav dryfire_pistol.wav dryfire_rifle.wav elite_clipout.wav elite_deploy.wav elite_fire.wav
        elite_leftclipin.wav elite_reloadstart.wav elite_rightclipin.wav elite_sliderelease.wav explode3.wav explode4.wav
        explode5.wav famas-1.wav famas-2.wav famas-burst.wav famas_boltpull.wav famas_boltslap.wav famas_clipin.wav
        famas_clipout.wav famas_forearm.wav fiveseven-1.wav fiveseven_clipin.wav fiveseven_clipout.wav
        fiveseven_slidepull.wav fiveseven_sliderelease.wav flashbang-1.wav flashbang-2.wav g3sg1-1.wav g3sg1_clipin.wav
        g3sg1_clipout.wav g3sg1_slide.wav galil-1.wav galil-2.wav galil_boltpull.wav galil_clipin.wav galil_clipout.wav
        generic_reload.wav glock18-1.wav glock18-2.wav grenade_hit1.wav grenade_hit2.wav grenade_hit3.wav he_bounce-1.wav
        hegrenade-1.wav hegrenade-2.wav knife_deploy1.wav knife_hit1.wav knife_hit2.wav knife_hit3.wav knife_hit4.wav
        knife_hitwall1.wav knife_slash1.wav knife_slash2.wav knife_stab.wav m249-1.wav m249-2.wav m249_boxin.wav
        m249_boxout.wav m249_chain.wav m249_coverdown.wav m249_coverup.wav m3-1.wav m3_insertshell.wav m3_pump.wav
        m4a1-1.wav m4a1_boltpull.wav m4a1_clipin.wav m4a1_clipout.wav m4a1_deploy.wav m4a1_silencer_off.wav
        m4a1_silencer_on.wav m4a1_unsil-1.wav m4a1_unsil-2.wav mac10-1.wav mac10_boltpull.wav mac10_clipin.wav
        mac10_clipout.wav mp5-1.wav mp5-2.wav mp5_clipin.wav mp5_clipout.wav mp5_slideback.wav p228-1.wav p228_clipin.wav
        p228_clipout.wav p228_slidepull.wav p228_sliderelease.wav p90-1.wav p90_boltpull.wav p90_clipin.wav p90_clipout.wav
        p90_cliprelease.wav pinpull.wav reload1.wav reload3.wav ric1.wav ric2.wav ric3.wav ric4.wav ric5.wav ric_conc-1.wav
        ric_conc-2.wav ric_metal-1.wav ric_metal-2.wav scout_bolt.wav scout_clipin.wav scout_clipout.wav scout_fire-1.wav
        sg550-1.wav sg550_boltpull.wav sg550_clipin.wav sg550_clipout.wav sg552-1.wav sg552-2.wav sg552_boltpull.wav
        sg552_clipin.wav sg552_clipout.wav sg_explode.wav slideback1.wav sliderelease1.wav tmp-1.wav tmp-2.wav ump45-1.wav
        ump45_boltslap.wav ump45_clipin.wav ump45_clipout.wav usp1.wav usp2.wav usp_clipin.wav usp_clipout.wav
        usp_silencer_off.wav usp_silencer_on.wav usp_slideback.wav usp_sliderelease.wav usp_unsil-1.wav xm1014-1.wav
        zoom.wav"""),
)


def _unpack(rows) -> frozenset[str]:
    return frozenset(f"{folder}/{name}" if folder else name for folder, names in rows for name in names.split())


BASE_MODELS = _unpack(_MODELS)
BASE_SOUNDS = _unpack(_SOUNDS)
