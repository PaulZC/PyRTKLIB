# Synthetic Stonehenge RTCM3 log (v2, real orbits, PPP-grade)

`examples/Stonehenge_20260620_235942UTC_24h_30s_MSM4.rtcm3` is SYNTHETIC data, not a real recording.

| | |
|---|---|
| Station | Stonehenge ground mark 51.178882 N, 1.826215 W, 149.5 m ellipsoidal (ITRF2020) |
| Antenna | `ADVNULLANTENNA`, 1.500 m above the mark (1006 height); no PCO/PCV |
| Receiver | `SEPT POLARX5` 5.5.0, serials `SYNTH-0001` (1033) |
| Time | 2880 epochs at 30 s, GPST 2026-06-21 00:00:00 (= 2026-06-20 23:59:42 UTC) to 23:59:30 |
| Messages | 1006 + 1033 every 5 min; MSM4 1074/1084/1094/1104/1114/1124/1134 every epoch; 1019/1020/1042/1046 at least every 2 min and on every new issue |

## Orbits and clocks
- The observations for GPS, GLONASS, Galileo, BeiDou and QZSS come from CODE MGEX final orbits (5 min) and clocks (30 s) (`COD0MGXFIN_20261720000_*`).
- A few GLONASS, BeiDou and QZSS satellites are missing from the CODE products. Those fall back to their real broadcast orbits.
- The ephemeris messages in the stream are the real broadcast records for 21 June 2026 (`BRDC00WRD_S_20261720000_01D_MN`). Each one is sent from its real first-transmission time.
- SBAS (EGNOS 121/123/136) and NavIC (I02/I06/I09) have no products available, so they use nominal orbits at their published slots.
- QZSS (J03) is only just above the horizon from Stonehenge, so it appears in 49 epochs only.

## Observation model
`make_stonehenge_rtcm.py` computes the following.

The geometric range is light-time iterated with the Sagnac correction. It runs from the satellite antenna phase centre to the receiver ARP:
- The satellite antenna phase centre is the centre of mass plus the igs20.atx PCO for each frequency, using nominal yaw attitude, plus nadir PCV.
- The receiver ARP is displaced by solid Earth tides.

The other terms are:
- Precise clocks, with the periodic relativistic term `-2 r.v/c^2` applied
- Shapiro delay
- Saastamoinen ZHD, a slowly varying ZWD and Niell mapping
- Klobuchar ionosphere, with the opposite sign on phase
- Carrier phase wind-up
- Integer ambiguities per pass
- Elevation-dependent code noise (0.12 to 0.6 m), multipath and phase noise (1.5 to 4.5 mm)

No ocean loading and no inter-signal code biases are simulated.

## Checks done
- RTKLIB 2.5.1 convbin, built from source, decodes all 2880 epochs. pyrtklib produces RINEX identical to convbin's, apart from the PGM line.
- I ran RTKLIB rnx2rtkp PPP-static with the CODE products and igs20.atx for GPS, G+R, G+R+E and G+R+E+C. Every combination returns the ARP to within 0.1 cm in east.
- In every combination, north is -2.8 cm and up is -5.4 cm. That is exactly the IERS permanent-tide displacement at this latitude. The data include it, as the IERS conventions require for ITRF (conventional tide-free) coordinates, but RTKLIB's tide model leaves it out. Software that follows IERS fully, such as CSRS-PPP, should recover the mark itself.

## Regenerate
    python make_stonehenge_rtcm.py --nav products/BRDC00WRD_S_20261720000_01D_MN.rnx.gz \
        --sp3 products/COD0MGXFIN_20261720000_01D_05M_ORB.SP3.gz \
        --clk products/COD0MGXFIN_20261720000_01D_30S_CLK.CLK.gz \
        --atx products/igs20.atx --out .

`--sp3` and `--clk` take several files, for example the neighbouring days. Use orbits and clocks from the same analysis centre.
