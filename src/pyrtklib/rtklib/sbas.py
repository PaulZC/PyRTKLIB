"""sbas.py : SBAS functions (port of RTKLIB sbas.c).

Decodes SBAS messages, reads SBAS log files (.sbs/.ems) and computes SBAS
satellite, ionosphere and troposphere corrections.

Copyright (C) 2007-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import math
import re

from pyrtklib.rtklib.rtklib_h import (
    MAXSAT,
    MAXBAND,
    SYS_GPS,
    SYS_GLO,
    SYS_SBS,
    SYS_QZS,
    MINPRNSBS,
    NSATSBS,
    P2_11,
    P2_31,
    P2_39,
    R2D,
    PI,
    CLIGHT,
    MAXSBSAGEF,
    MAXSBSAGEL,
    DTTOL,
    seph_t,
    sbsmsg_t,
    sbssatp_t,
)
from pyrtklib.rtklib.rtkcmn import (
    trace,
    getbitu,
    getbits,
    satno,
    satsys,
    gpst2time,
    time2gpst,
    epoch2time,
    timediff,
    time2str,
    screent,
    expath,
    ionppp,
    time2doy,
    rtk_crc24q,
    f32,
    gtime_t,
)
from pyrtklib.rtklib._sbas_tables import IGPBAND1, IGPBAND2

WEEKOFFSET = 1024


def getfield(buff, p, pos):
    """
    Find a comma separated field.

    :param bytes buff: data buffer
    :param str p: offset to start from
    :param list pos: field number (from 1)
    :return: offset of the field (-1: not found)
    :rtype: int
    """
    pos -= 1
    while pos > 0:
        p = buff.find(",", p)
        if p < 0:
            return -1
        pos -= 1
        p += 1
    return p


def varfcorr(udre):
    """
    Variance of fast correction (udre=UDRE+1).

    :param int udre: user differential range error index + 1
    :return: variance (m^2)
    :rtype: float
    """
    var = [
        0.052,
        0.0924,
        0.1444,
        0.283,
        0.4678,
        0.8315,
        1.2992,
        1.8709,
        2.5465,
        3.326,
        5.1968,
        20.7870,
        230.9661,
        2078.695,
    ]
    return var[udre - 1] if 0 < udre <= 14 else 0.0


def varicorr(give):
    """
    Variance of ionosphere correction (give=GIVEI+1).

    :param int give: grid ionosphere vertical error index + 1
    :return: variance (m^2)
    :rtype: float
    """
    var = [
        0.0084,
        0.0333,
        0.0749,
        0.1331,
        0.2079,
        0.2994,
        0.4075,
        0.5322,
        0.6735,
        0.8315,
        1.1974,
        1.8709,
        3.326,
        20.787,
        187.0826,
    ]
    return var[give - 1] if 0 < give <= 15 else 0.0


def degfcorr(ai):
    """
    Fast correction degradation.

    :param int ai: degradation factor index
    :return: degradation factor (m/s^2)
    :rtype: float
    """
    degf = [
        0.00000,
        0.00005,
        0.00009,
        0.00012,
        0.00015,
        0.00020,
        0.00030,
        0.00045,
        0.00060,
        0.00090,
        0.00150,
        0.00210,
        0.00270,
        0.00330,
        0.00460,
        0.00580,
    ]
    return degf[ai] if 0 < ai <= 15 else 0.0058


def decode_sbstype1(msg, sbssat):
    """
    Decode type 1: PRN masks.

    :param sbsmsg_t msg: SBAS message
    :param sbssat_t sbssat: SBAS satellite corrections
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_sbstype1:\n")
    # a satellite can move to another slot: keep its own corrections
    old = {p.sat: p for p in sbssat.sat[: sbssat.nsat] if p.sat}
    sbssat.sat = [sbssatp_t() for _ in range(MAXSAT)]
    n = 0
    i = 1
    while i <= 210 and n < MAXSAT:
        if getbitu(msg.msg, 13 + i, 1):
            if i <= 37:
                sat = satno(SYS_GPS, i)
            elif i <= 61:
                sat = satno(SYS_GLO, i - 37)
            elif i <= 119:
                sat = 0
            elif i <= 138:
                sat = satno(SYS_SBS, i)
            elif i <= 182:
                sat = 0
            elif i <= 192:
                sat = satno(SYS_SBS, i + 10)
            elif i <= 202:
                sat = satno(SYS_QZS, i)
            else:
                sat = 0
            if sat in old:
                sbssat.sat[n] = old[sat]
            sbssat.sat[n].sat = sat
            n += 1
        i += 1
    sbssat.iodp = getbitu(msg.msg, 224, 2)
    sbssat.nsat = n
    trace(5, "decode_sbstype1: nprn=%d iodp=%d\n" % (n, sbssat.iodp))
    return 1


def decode_sbstype2(msg, sbssat):
    """
    Decode type 2-5, 0: fast corrections.

    :param sbsmsg_t msg: SBAS message
    :param sbssat_t sbssat: SBAS satellite corrections
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_sbstype2:\n")
    if sbssat.iodp != getbitu(msg.msg, 16, 2):
        return 0
    type_ = getbitu(msg.msg, 8, 6)
    iodf = getbitu(msg.msg, 14, 2)
    for i in range(13):
        j = 13 * ((2 if type_ == 0 else type_) - 2) + i
        if j >= sbssat.nsat:
            break
        fc = sbssat.sat[j].fcorr
        udre = getbitu(msg.msg, 174 + 4 * i, 4)
        t0 = fc.t0
        prc = fc.prc
        fc.t0 = gpst2time(msg.week, msg.tow)
        fc.prc = getbits(msg.msg, 18 + i * 12, 12) * 0.125
        fc.udre = udre + 1
        dt = timediff(fc.t0, t0)
        if t0.time == 0 or dt <= 0.0 or 18.0 < dt or fc.ai == 0:
            fc.rrc = 0.0
            fc.dt = 0.0
        else:
            fc.rrc = (fc.prc - prc) / dt
            fc.dt = dt
        fc.iodf = iodf
    trace(5, "decode_sbstype2: type=%d iodf=%d\n" % (type_, iodf))
    return 1


def decode_sbstype6(msg, sbssat):
    """
    Decode type 6: integrity info.

    :param sbsmsg_t msg: SBAS message
    :param sbssat_t sbssat: SBAS satellite corrections
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_sbstype6:\n")
    iodf = [getbitu(msg.msg, 14 + i * 2, 2) for i in range(4)]
    i = 0
    while i < sbssat.nsat and i <= 51:
        if sbssat.sat[i].fcorr.iodf != iodf[i // 13]:
            i += 1
            continue
        udre = getbitu(msg.msg, 22 + i * 4, 4)
        sbssat.sat[i].fcorr.udre = udre + 1
        i += 1
    trace(5, "decode_sbstype6: iodf=%d %d %d %d\n" % tuple(iodf))
    return 1


def decode_sbstype7(msg, sbssat):
    """
    Decode type 7: fast correction degradation factor.

    :param sbsmsg_t msg: SBAS message
    :param sbssat_t sbssat: SBAS satellite corrections
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_sbstype7\n")
    if sbssat.iodp != getbitu(msg.msg, 18, 2):
        return 0
    sbssat.tlat = getbitu(msg.msg, 14, 4)
    i = 0
    while i < sbssat.nsat and i <= 51:
        sbssat.sat[i].fcorr.ai = getbitu(msg.msg, 22 + i * 4, 4)
        i += 1
    return 1


def _sbs_seph_table(nav):
    """SBAS GEO ephemerides as C keeps them: nav.seph, current [0:NSATSBS],
    previous [NSATSBS:2*NSATSBS] (None if nav.seph is not allocated).
    A shorter nav.seph (from a RINEX file) is padded so that the C writes
    beyond nav.ns stay invisible to selseph(), which only looks at nav.ns"""
    if not getattr(nav, "seph", None):
        return None
    if len(nav.seph) < NSATSBS * 2:
        nav.seph.extend(seph_t() for _ in range(NSATSBS * 2 - len(nav.seph)))
    return nav.seph


def decode_sbstype9(msg, nav):
    """
    Decode type 9: geo navigation message.

    :param sbsmsg_t msg: SBAS message
    :param nav_t nav: navigation data
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_sbstype9:\n")
    sat = satno(SYS_SBS, msg.prn)
    if not sat:
        trace(2, "invalid prn in sbas type 9: prn=%3d\n" % msg.prn)
        return 0
    t = getbitu(msg.msg, 22, 13) * 16 - int(math.fmod(msg.tow, 86400))
    if t <= -43200:
        t += 86400
    elif t > 43200:
        t -= 86400
    seph = seph_t()
    seph.sat = sat
    seph.t0 = gpst2time(msg.week, msg.tow + t)
    seph.tof = gpst2time(msg.week, msg.tow)
    seph.sva = getbitu(msg.msg, 35, 4)
    seph.svh = 1 if seph.sva == 15 else 0
    seph.pos[0] = getbits(msg.msg, 39, 30) * 0.08
    seph.pos[1] = getbits(msg.msg, 69, 30) * 0.08
    seph.pos[2] = getbits(msg.msg, 99, 25) * 0.4
    seph.vel[0] = getbits(msg.msg, 124, 17) * 0.000625
    seph.vel[1] = getbits(msg.msg, 141, 17) * 0.000625
    seph.vel[2] = getbits(msg.msg, 158, 18) * 0.004
    seph.acc[0] = getbits(msg.msg, 176, 10) * 0.0000125
    seph.acc[1] = getbits(msg.msg, 186, 10) * 0.0000125
    seph.acc[2] = getbits(msg.msg, 196, 10) * 0.0000625
    seph.af0 = getbits(msg.msg, 206, 12) * P2_31
    seph.af1 = getbits(msg.msg, 218, 8) * P2_39 / 2.0
    i = msg.prn - MINPRNSBS
    tbl = _sbs_seph_table(nav)
    if tbl is None or abs(timediff(tbl[i].t0, seph.t0)) < 1e-3:  # not change
        return 0
    tbl[NSATSBS + i] = tbl[i]
    tbl[i] = seph
    trace(5, "decode_sbstype9: prn=%d\n" % msg.prn)
    return 1


def decode_sbstype18(msg, sbsion):
    """
    Decode type 18: ionospheric grid point masks.

    :param sbsmsg_t msg: SBAS message
    :param list sbsion: SBAS ionosphere corrections
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    band = getbitu(msg.msg, 18, 4)
    trace(4, "decode_sbstype18:\n")
    if 0 <= band <= 8:
        p = IGPBAND1[band]
        m = 8
    elif 9 <= band <= 10:
        p = IGPBAND2[band - 9]
        m = 5
    else:
        return 0
    sbsion[band].iodi = getbitu(msg.msg, 22, 2)
    n = 0
    for i in range(1, 202):
        if not getbitu(msg.msg, 23 + i, 1):
            continue
        for j in range(m):
            x, y, bits, bite = p[j]
            if i < bits or bite < i:
                continue
            igp = sbsion[band].igp[n]
            igp.lat = y[i - bits] if band <= 8 else x
            igp.lon = x if band <= 8 else y[i - bits]
            n += 1
            break
    sbsion[band].nigp = n
    trace(5, "decode_sbstype18: band=%d nigp=%d\n" % (band, n))
    return 1


def decode_longcorr0(msg, p, sbssat):
    """
    Decode half long term correction (vel code=0).

    :param sbsmsg_t msg: SBAS message
    :param int p: offset of the field in the buffer
    :param sbssat_t sbssat: SBAS satellite corrections
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    n = getbitu(msg.msg, p, 6)
    trace(4, "decode_longcorr0:\n")
    if n == 0 or n > MAXSAT:
        return 0
    lc = sbssat.sat[n - 1].lcorr
    lc.iode = getbitu(msg.msg, p + 6, 8)
    for i in range(3):
        lc.dpos[i] = getbits(msg.msg, p + 14 + 9 * i, 9) * 0.125
        lc.dvel[i] = 0.0
    lc.daf0 = getbits(msg.msg, p + 41, 10) * P2_31
    lc.daf1 = 0.0
    lc.t0 = gpst2time(msg.week, msg.tow)
    trace(5, "decode_longcorr0:sat=%2d\n" % sbssat.sat[n - 1].sat)
    return 1


def decode_longcorr1(msg, p, sbssat):
    """
    Decode half long term correction (vel code=1).

    :param sbsmsg_t msg: SBAS message
    :param int p: offset of the field in the buffer
    :param sbssat_t sbssat: SBAS satellite corrections
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    n = getbitu(msg.msg, p, 6)
    trace(4, "decode_longcorr1:\n")
    if n == 0 or n > MAXSAT:
        return 0
    lc = sbssat.sat[n - 1].lcorr
    lc.iode = getbitu(msg.msg, p + 6, 8)
    for i in range(3):
        lc.dpos[i] = getbits(msg.msg, p + 14 + i * 11, 11) * 0.125
        lc.dvel[i] = getbits(msg.msg, p + 58 + i * 8, 8) * P2_11
    lc.daf0 = getbits(msg.msg, p + 47, 11) * P2_31
    lc.daf1 = getbits(msg.msg, p + 82, 8) * P2_39
    t = getbitu(msg.msg, p + 90, 13) * 16 - int(math.fmod(msg.tow, 86400))
    if t <= -43200:
        t += 86400
    elif t > 43200:
        t -= 86400
    lc.t0 = gpst2time(msg.week, msg.tow + t)
    trace(5, "decode_longcorr1: sat=%2d\n" % sbssat.sat[n - 1].sat)
    return 1


def decode_longcorrh(msg, p, sbssat):
    """
    Decode half long term correction.

    :param sbsmsg_t msg: SBAS message
    :param int p: offset of the field in the buffer
    :param sbssat_t sbssat: SBAS satellite corrections
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_longcorrh:\n")
    if getbitu(msg.msg, p, 1) == 0:
        if sbssat.iodp == getbitu(msg.msg, p + 103, 2):
            return (
                1
                if (
                    decode_longcorr0(msg, p + 1, sbssat)
                    and decode_longcorr0(msg, p + 52, sbssat)
                )
                else 0
            )
    elif sbssat.iodp == getbitu(msg.msg, p + 104, 2):
        return decode_longcorr1(msg, p + 1, sbssat)
    return 0


def decode_sbstype24(msg, sbssat):
    """
    Decode type 24: mixed fast/long term correction.

    :param sbsmsg_t msg: SBAS message
    :param sbssat_t sbssat: SBAS satellite corrections
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_sbstype24:\n")
    if sbssat.iodp != getbitu(msg.msg, 110, 2):
        return 0
    blk = getbitu(msg.msg, 112, 2)
    iodf = getbitu(msg.msg, 114, 2)
    for i in range(6):
        j = 13 * blk + i
        if j >= sbssat.nsat:
            break
        udre = getbitu(msg.msg, 86 + 4 * i, 4)
        fc = sbssat.sat[j].fcorr
        fc.t0 = gpst2time(msg.week, msg.tow)
        fc.prc = getbits(msg.msg, 14 + i * 12, 12) * 0.125
        fc.udre = udre + 1
        fc.iodf = iodf
    return decode_longcorrh(msg, 120, sbssat)


def decode_sbstype25(msg, sbssat):
    """
    Decode type 25: long term satellite error correction.

    :param sbsmsg_t msg: SBAS message
    :param sbssat_t sbssat: SBAS satellite corrections
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    trace(4, "decode_sbstype25:\n")
    return (
        1
        if (decode_longcorrh(msg, 14, sbssat) and decode_longcorrh(msg, 120, sbssat))
        else 0
    )


def decode_sbstype26(msg, sbsion):
    """
    Decode type 26: ionospheric delay corrections.

    :param sbsmsg_t msg: SBAS message
    :param list sbsion: SBAS ionosphere corrections
    :return: status (1: ok, 0: error)
    :rtype: int
    """
    band = getbitu(msg.msg, 14, 4)
    trace(4, "decode_sbstype26:\n")
    if band > MAXBAND or sbsion[band].iodi != getbitu(msg.msg, 217, 2):
        return 0
    block = getbitu(msg.msg, 18, 4)
    for i in range(15):
        j = block * 15 + i
        if j >= sbsion[band].nigp:
            continue
        give = getbitu(msg.msg, 22 + i * 13 + 9, 4)
        delay = getbitu(msg.msg, 22 + i * 13, 9)
        igp = sbsion[band].igp[j]
        igp.t0 = gpst2time(msg.week, msg.tow)
        igp.delay = 0.0 if delay == 0x1FF else f32(delay * f32(0.125))
        igp.give = give + 1
        if igp.give >= 16:
            igp.give = 0
    trace(5, "decode_sbstype26: band=%d block=%d\n" % (band, block))
    return 1


def sbsupdatecorr(msg, nav):
    """
    Update the SBAS corrections in the navigation data with a message.

    :param sbsmsg_t msg: SBAS message
    :param nav_t nav: navigation data
    :return: message type (-1: error or not supported type)
    :rtype: int
    """
    type_ = getbitu(msg.msg, 8, 6)
    stat = -1
    trace(3, "sbsupdatecorr: type=%d\n" % type_)
    if msg.week == 0:
        return -1
    if type_ in (0, 2, 3, 4, 5):
        stat = decode_sbstype2(msg, nav.sbssat)
    elif type_ == 1:
        stat = decode_sbstype1(msg, nav.sbssat)
    elif type_ == 6:
        stat = decode_sbstype6(msg, nav.sbssat)
    elif type_ == 7:
        stat = decode_sbstype7(msg, nav.sbssat)
    elif type_ == 9:
        stat = decode_sbstype9(msg, nav)
    elif type_ == 18:
        stat = decode_sbstype18(msg, nav.sbsion)
    elif type_ == 24:
        stat = decode_sbstype24(msg, nav.sbssat)
    elif type_ == 25:
        stat = decode_sbstype25(msg, nav.sbssat)
    elif type_ == 26:
        stat = decode_sbstype26(msg, nav.sbsion)
    return type_ if stat else -1


_INT = r"\s*[+-]?\d+"
_FLT = r"\s*[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?"


def _scan(fmt_re, s):
    m = re.match(fmt_re, s)
    return m


def readmsgs(file, sel, ts, te, sbs):
    """
    Read SBAS log file.

    :param str file: file path
    :param int sel: SBAS satellite PRN number (0: all)
    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param sbs_t sbs: SBAS messages
    """
    trace(3, "readmsgs: file=%s sel=%d\n" % (file, sel))
    try:
        fp = open(file, "r", encoding="latin-1")
    except OSError:
        trace(2, "sbas message file open error: %s\n" % file)
        return
    with fp:
        while True:
            buff = fp.readline(255)
            if not buff:
                break
            p = -1
            m = re.match(r"(%s)(%s)(%s)" % (_INT, _FLT, _INT), buff)
            m2 = re.match(r"(%s)" % _INT + r"(%s)" % _FLT * 6 + r"(%s)" % _INT, buff)
            if m and ": " in buff:
                week, tow, prn = int(m.group(1)), float(m.group(2)), int(m.group(3))
                p = buff.index(": ") + 2
            elif m2:
                g = m2.groups()
                prn = int(g[0])
                ep = [float(v) for v in g[1:7]]
                msgn = int(g[7])
                ep[0] += 2000.0 if ep[0] < 70.0 else 1900.0
                tow, week = time2gpst(epoch2time(ep))
                p = 25 if msgn >= 10 else 24
            elif buff.startswith("#RAWWAASFRAMEA"):
                p = getfield(buff, 0, 6)
                if p < 0:
                    continue
                mm = re.match(r"(%s),(%s)" % (_INT, _FLT), buff[p:])
                if not mm:
                    continue
                week, tow = int(mm.group(1)), float(mm.group(2))
                p = buff.find(";", p + 1)
                if p < 0:
                    continue
                p += 1
                mm = re.match(r"(%s),(%s)" % (_INT, _INT), buff[p:])
                if not mm:
                    continue
                prn = int(mm.group(2))
                p = getfield(buff, p, 4)
                if p < 0:
                    continue
            elif buff.startswith("$FRMA"):
                p = getfield(buff, 0, 2)
                if p < 0:
                    continue
                mm = re.match(r"(%s),(%s),(%s)" % (_INT, _FLT, _INT), buff[p:])
                if not mm:
                    continue
                week, tow, prn = int(mm.group(1)), float(mm.group(2)), int(mm.group(3))
                p = getfield(buff, p, 6)
                if p < 0:
                    continue
                if week < WEEKOFFSET:
                    week += WEEKOFFSET
            else:
                continue
            if sel not in (0, prn):
                continue
            time = gpst2time(week, tow)
            if not screent(time, ts, te, 0.0):
                continue
            msg = sbsmsg_t()
            msg.week = week
            msg.tow = int(tow + 0.5)
            msg.prn = prn
            i = 0
            while (
                p - 1 >= 0
                and p < len(buff)
                and buff[p - 1] != "\0"
                and buff[p] != "\0"
                and i < 29
            ):
                mm = re.match(r"\s*([0-9A-Fa-f]{1,2})", buff[p : p + 2])
                if mm:
                    msg.msg[i] = int(mm.group(1), 16) & 0xFF
                p += 2
                i += 1
            msg.msg[28] &= 0xC0
            sbs.msgs.append(msg)
            sbs.n = len(sbs.msgs)


def _cmpkey(q):
    return (q.week, q.tow, q.prn)


def sbsreadmsgt(file, sel, ts, te, sbs):
    """
    Read SBAS message log files (.sbs or .ems) in a time window.

    :param str file: SBAS message file (wild-card ``*`` is expanded)
    :param int sel: SBAS satellite PRN number selection (0: all)
    :param gtime_t ts: start time (time.time == 0: no limit)
    :param gtime_t te: end time (time.time == 0: no limit)
    :param sbs_t sbs: SBAS messages
    :return: number of SBAS messages
    :rtype: int
    """
    trace(3, "sbsreadmsgt: file=%s sel=%d\n" % (file, sel))
    for f in expath(file):
        k = f.rfind(".")
        if k < 0:
            continue
        if f[k:] not in (".sbs", ".SBS", ".ems", ".EMS"):
            continue
        readmsgs(f, sel, ts, te, sbs)
    if sbs.msgs:
        sbs.msgs.sort(key=_cmpkey)
    sbs.n = len(sbs.msgs)
    return sbs.n


def sbsreadmsg(file, sel, sbs):
    """
    Read SBAS message log files (.sbs or .ems).

    :param str file: file path
    :param int sel: SBAS satellite PRN number (0: all)
    :param sbs_t sbs: SBAS messages
    :return: number of messages
    :rtype: int
    """
    trace(3, "sbsreadmsg: file=%s sel=%d\n" % (file, sel))
    return sbsreadmsgt(file, sel, gtime_t(), gtime_t(), sbs)


def sbsoutmsg(fp, sbsmsg):
    """
    Write an SBAS message record in the RTKLIB log format.

    :param file fp: output file pointer
    :param sbsmsg_t sbsmsg: SBAS messages
    """
    prn = sbsmsg.prn
    type_ = sbsmsg.msg[1] >> 2
    trace(4, "sbsoutmsg:\n")
    fp.write("%4d %6d %3d %2d : " % (sbsmsg.week, sbsmsg.tow, prn, type_))
    fp.write("".join("%02X" % sbsmsg.msg[i] for i in range(29)))
    fp.write("\n")


def searchigp(time, pos, ion):  # pylint: disable=unused-argument
    """
    Search the ionospheric grid points around a pierce point.

    :param gtime_t time: time
    :param list pos: pierce point position {lat,lon} (rad)
    :param list ion: SBAS ionospheric corrections
    :return: (four grid points, x position in the cell, y position in the cell)
    :rtype: tuple
    """
    lat = pos[0] * R2D
    lon = pos[1] * R2D
    trace(4, "searchigp: pos=%.3f %.3f\n" % (pos[0] * R2D, pos[1] * R2D))
    igp = [None] * 4
    latp = [0, 0]
    lonp = [0] * 4
    if lon >= 180.0:
        lon -= 360.0
    if -55.0 <= lat < 55.0:
        latp[0] = int(math.floor(lat / 5.0)) * 5
        latp[1] = latp[0] + 5
        lonp[0] = lonp[1] = int(math.floor(lon / 5.0)) * 5
        lonp[2] = lonp[3] = lonp[0] + 5
        x = (lon - lonp[0]) / 5.0
        y = (lat - latp[0]) / 5.0
    else:
        latp[0] = int(math.floor((lat - 5.0) / 10.0)) * 10 + 5
        latp[1] = latp[0] + 10
        lonp[0] = lonp[1] = int(math.floor(lon / 10.0)) * 10
        lonp[2] = lonp[3] = lonp[0] + 10
        x = (lon - lonp[0]) / 10.0
        y = (lat - latp[0]) / 10.0
        if 75.0 <= lat < 85.0:
            lonp[1] = int(math.floor(lon / 90.0)) * 90
            lonp[3] = lonp[1] + 90
        elif -85.0 <= lat < -75.0:
            lonp[0] = int(math.floor((lon - 50.0) / 90.0)) * 90 + 40
            lonp[2] = lonp[0] + 90
        elif lat >= 85.0:
            for i in range(4):
                lonp[i] = int(math.floor(lon / 90.0)) * 90
        elif lat < -85.0:
            for i in range(4):
                lonp[i] = int(math.floor((lon - 50.0) / 90.0)) * 90 + 40
    for i in range(4):
        if lonp[i] == 180:
            lonp[i] = -180
    for i in range(MAXBAND + 1):
        for k in range(ion[i].nigp):
            p = ion[i].igp[k]
            if p.t0.time == 0:
                continue
            if p.lat == latp[0] and p.lon == lonp[0] and p.give > 0:
                igp[0] = p
            elif p.lat == latp[1] and p.lon == lonp[1] and p.give > 0:
                igp[1] = p
            elif p.lat == latp[0] and p.lon == lonp[2] and p.give > 0:
                igp[2] = p
            elif p.lat == latp[1] and p.lon == lonp[3] and p.give > 0:
                igp[3] = p
            if igp[0] and igp[1] and igp[2] and igp[3]:
                return igp, x, y
    return igp, x, y


def sbsioncorr(time, nav, pos, azel, delay, var):
    """
    SBAS ionospheric delay correction.

    :param gtime_t time: time
    :param nav_t nav: navigation data
    :param list pos: receiver position {lat,lon,height} (rad/m)
    :param list azel: satellite azimuth/elevation angle (rad)
    :param list delay: slant ionospheric delay (L1) (m), output
    :param list var: variance output (m^2), as a one-element list
    :return: status (1: ok, 0: no correction)
    :rtype: int
    """
    re_, hion = 6378.1363, 350.0
    err = 0
    w = [0.0] * 4
    trace(
        4,
        "sbsioncorr: pos=%.3f %.3f azel=%.3f %.3f\n"
        % (pos[0] * R2D, pos[1] * R2D, azel[0] * R2D, azel[1] * R2D),
    )
    delay[0] = var[0] = 0.0
    if pos[2] < -100.0 or azel[1] <= 0:
        return 1
    posp = [0.0] * 3
    fp = ionppp(pos, azel, re_, hion, posp)
    igp, x, y = searchigp(time, posp, nav.sbsion)
    if igp[0] and igp[1] and igp[2] and igp[3]:
        w[0] = (1.0 - x) * (1.0 - y)
        w[1] = (1.0 - x) * y
        w[2] = x * (1.0 - y)
        w[3] = x * y
    elif igp[0] and igp[1] and igp[2]:
        w[1] = y
        w[2] = x
        w[0] = 1.0 - w[1] - w[2]
        if w[0] < 0.0:
            err = 1
    elif igp[0] and igp[2] and igp[3]:
        w[0] = 1.0 - x
        w[3] = y
        w[2] = 1.0 - w[0] - w[3]
        if w[2] < 0.0:
            err = 1
    elif igp[0] and igp[1] and igp[3]:
        w[0] = 1.0 - y
        w[3] = x
        w[1] = 1.0 - w[0] - w[3]
        if w[1] < 0.0:
            err = 1
    elif igp[1] and igp[2] and igp[3]:
        w[1] = 1.0 - x
        w[2] = 1.0 - y
        w[3] = 1.0 - w[1] - w[2]
        if w[3] < 0.0:
            err = 1
    else:
        err = 1
    if err:
        trace(
            2,
            "no sbas iono correction: lat=%3.0f lon=%4.0f\n"
            % (posp[0] * R2D, posp[1] * R2D),
        )
        return 0
    for i in range(4):
        if not igp[i]:
            continue
        t = timediff(time, igp[i].t0)
        delay[0] += w[i] * igp[i].delay
        var[0] += w[i] * varicorr(igp[i].give) * 9e-8 * abs(t)
    delay[0] *= fp
    var[0] *= fp * fp
    trace(5, "sbsioncorr: dion=%7.2f sig=%7.2f\n" % (delay[0], math.sqrt(var[0])))
    return 1


_METPRM = [
    [1013.25, 299.65, 26.31, 6.30e-3, 2.77, 0.00, 0.00, 0.00, 0.00e-3, 0.00],
    [1017.25, 294.15, 21.79, 6.05e-3, 3.15, -3.75, 7.00, 8.85, 0.25e-3, 0.33],
    [1015.75, 283.15, 11.66, 5.58e-3, 2.57, -2.25, 11.00, 7.24, 0.32e-3, 0.46],
    [1011.75, 272.15, 6.78, 5.39e-3, 1.81, -1.75, 15.00, 5.36, 0.81e-3, 0.74],
    [1013.00, 263.65, 4.11, 4.53e-3, 1.55, -0.50, 14.50, 3.39, 0.62e-3, 0.30],
]


def getmet(lat):
    """
    Get meteorological parameters.

    :param float lat: latitude (deg)
    :return: meteorological parameters
    :rtype: list
    """
    lat = abs(lat)
    if lat <= 15.0:
        return list(_METPRM[0])
    if lat >= 75.0:
        return list(_METPRM[4])
    j = int(lat / 15.0)
    a = (lat - j * 15.0) / 15.0
    return [(1.0 - a) * _METPRM[j - 1][i] + a * _METPRM[j][i] for i in range(10)]


_trop_cache = {"pos": [0.0, 0.0, 0.0], "zh": 0.0, "zw": 0.0}


def sbstropcorr(time, pos, azel, var):
    """
    SBAS (MOPS) tropospheric delay model.

    :param gtime_t time: time
    :param list pos: geodetic position {lat,lon,h} (rad,m)
    :param list azel: azimuth/elevation angle {az,el} (rad)
    :param list var: variance output (m^2), as a one-element list
    :return: slant tropospheric delay (m)
    :rtype: float
    """
    k1, k2, rd, gm, g = 77.604, 382000.0, 287.054, 9.784, 9.80665
    trace(
        4,
        "sbstropcorr: pos=%.3f %.3f azel=%.3f %.3f\n"
        % (pos[0] * R2D, pos[1] * R2D, azel[0] * R2D, azel[1] * R2D),
    )
    if pos[2] < -100.0 or 10000.0 < pos[2] or azel[1] <= 0:
        var[0] = 0.0
        return 0.0
    c_ = _trop_cache
    pos_ = c_["pos"]
    if (
        c_["zh"] == 0.0
        or abs(pos[0] - pos_[0]) > 1e-7
        or abs(pos[1] - pos_[1]) > 1e-7
        or abs(pos[2] - pos_[2]) > 1.0
    ):
        met = getmet(pos[0] * R2D)
        c = math.cos(
            2.0 * PI * (time2doy(time) - (28.0 if pos[0] >= 0.0 else 211.0)) / 365.25
        )
        for i in range(5):
            met[i] -= met[i + 5] * c
        zh = 1e-6 * k1 * rd * met[0] / gm
        zw = 1e-6 * k2 * rd / (gm * (met[4] + 1.0) - met[3] * rd) * met[2] / met[1]
        h = pos[2]
        zh *= math.pow(1.0 - met[3] * h / met[1], g / (rd * met[3]))
        zw *= math.pow(
            1.0 - met[3] * h / met[1], (met[4] + 1.0) * g / (rd * met[3]) - 1.0
        )
        c_["zh"] = zh
        c_["zw"] = zw
        c_["pos"] = [pos[0], pos[1], pos[2]]
    sinel = math.sin(azel[1])
    m = 1.001 / math.sqrt(0.002001 + sinel * sinel)
    var[0] = 0.12 * 0.12 * m * m
    return (c_["zh"] + c_["zw"]) * m


def sbslongcorr(time, sat, sbssat, drs):
    """
    SBAS long term satellite error correction.

    :param gtime_t time: time
    :param int sat: satellite number
    :param sbssat_t sbssat: SBAS satellite corrections
    :param list drs: satellite position correction (m), output
    :return: (status (1: ok, 0: no correction), clock correction (s))
    :rtype: tuple
    """
    trace(3, "sbslongcorr: sat=%2d\n" % sat)
    for k in range(sbssat.nsat):
        p = sbssat.sat[k]
        if p.sat != sat or p.lcorr.t0.time == 0:
            continue
        t = timediff(time, p.lcorr.t0)
        if abs(t) > MAXSBSAGEL:
            trace(
                2,
                "sbas long-term correction expired: %s sat=%2d t=%5.0f\n"
                % (time2str(time, 0), sat, t),
            )
            return 0, 0.0
        for i in range(3):
            drs[i] = p.lcorr.dpos[i] + p.lcorr.dvel[i] * t
        ddts = p.lcorr.daf0 + p.lcorr.daf1 * t
        trace(
            5,
            "sbslongcorr: sat=%2d drs=%7.2f%7.2f%7.2f ddts=%7.2f\n"
            % (sat, drs[0], drs[1], drs[2], ddts * CLIGHT),
        )
        return 1, ddts
    if satsys(sat)[0] == SYS_SBS:
        return 1, 0.0
    trace(2, "no sbas long-term correction: %s sat=%2d\n" % (time2str(time, 0), sat))
    return 0, 0.0


def sbsfastcorr(time, sat, sbssat):
    """
    SBAS fast correction.

    :param gtime_t time: time
    :param int sat: satellite number
    :param sbssat_t sbssat: SBAS satellite corrections
    :return: (status (1: ok, 0: no correction), range correction (m), variance (m^2))
    :rtype: tuple
    """
    trace(3, "sbsfastcorr: sat=%2d\n" % sat)
    for k in range(sbssat.nsat):
        p = sbssat.sat[k]
        if p.sat != sat:
            continue
        if p.fcorr.t0.time == 0:
            break
        t = timediff(time, p.fcorr.t0) + sbssat.tlat
        if abs(t) > MAXSBSAGEF or p.fcorr.udre >= 15:
            continue
        prc = p.fcorr.prc
        var = varfcorr(p.fcorr.udre) + degfcorr(p.fcorr.ai) * t * t / 2.0
        trace(
            5,
            "sbsfastcorr: sat=%3d prc=%7.2f sig=%7.2f t=%5.0f\n"
            % (sat, prc, math.sqrt(var), t),
        )
        return 1, prc, var
    trace(2, "no sbas fast correction: %s sat=%2d\n" % (time2str(time, 0), sat))
    return 0, 0.0, 0.0


def sbssatcorr(time, sat, nav, rs, dts, var):
    """
    SBAS satellite ephemeris and clock correction.

    :param gtime_t time: reception time
    :param int sat: satellite
    :param nav_t nav: navigation data
    :param list rs: sat position and corrected {x,y,z} (ECEF) (m), updated
    :param list dts: sat clock bias and corrected (s), updated
    :param list var: sat position and clock variance (m^2), output
    :return: status (1: ok, 0: no correction)
    :rtype: int
    """
    drs = [0.0] * 3
    trace(3, "sbssatcorr : sat=%2d\n" % sat)
    stat, dclk = sbslongcorr(time, sat, nav.sbssat, drs)
    if not stat:
        return 0
    stat, prc, v = sbsfastcorr(time, sat, nav.sbssat)
    if not stat:
        return 0
    if isinstance(var, list):
        var[0] = v
    for i in range(3):
        rs[i] += drs[i]
    dts[0] += dclk + prc / CLIGHT
    trace(
        4,
        "sbssatcorr: sat=%2d drs=%6.3f %6.3f %6.3f dclk=%.3f %.3f var=%.3f\n"
        % (sat, drs[0], drs[1], drs[2], dclk, prc / CLIGHT, v),
    )
    return 1


def sbsdecodemsg(time, prn, words, sbsmsg):
    """
    Decode an SBAS message frame and check its CRC.

    :param gtime_t time: reception time
    :param int prn: SBAS satellite PRN number
    :param list words: message words from the receiver
    :param sbsmsg_t sbsmsg: SBAS message, output
    :return: status (1: ok, 0: CRC error)
    :rtype: int
    """
    trace(5, "sbsdecodemsg: prn=%d\n" % prn)
    if time.time == 0:
        return 0
    tow, sbsmsg.week = time2gpst(time)
    sbsmsg.tow = int(tow + DTTOL)
    sbsmsg.prn = prn
    for i in range(7):
        for j in range(4):
            sbsmsg.msg[i * 4 + j] = (words[i] >> ((3 - j) * 8)) & 0xFF
    sbsmsg.msg[28] = ((words[7] >> 18) & 0xFF) & 0xC0
    f = bytearray(29)
    for i in range(28, 0, -1):
        f[i] = ((sbsmsg.msg[i] >> 6) + (sbsmsg.msg[i - 1] << 2)) & 0xFF
    f[0] = sbsmsg.msg[0] >> 6
    return 1 if rtk_crc24q(f, 29) == (words[7] & 0xFFFFFF) else 0
