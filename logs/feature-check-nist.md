# Feature check

- kernel: solidcraft-cli 0.53.0 at C:\dev\solidcraft\target\release\solidcraft-cli.exe (checkout C:\dev\solidcraft, commit 3e72c48ca of 2026-11-30 18:01)
- rebuilt, does not match: 12
- not fully decoded: 6
- TBD features: VarFillet_c (variable fillets), moRib_c (ribs), moSplit_c (splits), moCurvePattern_c (curve patterns), moDraft_c (drafts - angle read, faces in solid)

**2026-12-02:** 3D sketches (mo3DProfileFeature_c) now fully decoded. NIST FTC 10 fully decoded (0 TBD).

| Part | Result | Notes |
|---|---|---|
| nist_ctc_01_asme1_SW1201_rd.SLDPRT | mismatch | no build to compare |
| nist_ctc_02_asme1_SW1201_rc.SLDPRT | not fully decoded | 3DSketch1: mo3DProfileFeature_c not converted yet |
| nist_ctc_03_asme1_SW1201_rc.SLDPRT | mismatch | no build to compare |
| nist_ctc_04_asme1_SW1201_rd.SLDPRT | mismatch | no build to compare |
| nist_ctc_05_asme1_SW1201_rd.SLDPRT | mismatch | no build to compare |
| nist_ctc_01_asme1_rd_sw1802.SLDPRT | mismatch | too much material (+0.6%): a loop is an island, or a cut didn't take |
| nist_ctc_02_asme1_rc_sw1802.SLDPRT | not fully decoded | 3DSketch1: mo3DProfileFeature_c not converted yet |
| nist_ctc_03_asme1_rc_sw1802.SLDPRT | mismatch | no build to compare |
| nist_ctc_04_asme1_rd_sw1802.SLDPRT | mismatch | no build to compare |
| nist_ctc_05_asme1_rd_sw1802.SLDPRT | mismatch | no build to compare |
| nist_ftc_06_asme1_rd_sw1802.SLDPRT | mismatch | no build to compare |
| nist_ftc_07_asme1_rd_sw1802.SLDPRT | not fully decoded | VarFillet1: VarFillet_c not converted yet; VarFillet3: VarFillet_c not converted yet; Sketch38: sketch text: SolidWorks keeps the words, size and place but not the letters' shapes, so SolidCraft's own lettering can't be matched to the solid exactly |
| nist_ftc_08_asme1_rc_sw1802.SLDPRT | mismatch | no build to compare |
| nist_ftc_09_asme1_rd_sw1802.SLDPRT | not fully decoded | Sketch30: sketch text: SolidWorks keeps the words, size and place but not the letters' shapes, so SolidCraft's own lettering can't be matched to the solid exactly |
| nist_ftc_10_asme1_rb_sw1802.SLDPRT | fully decoded | 3D sketch now converted; TBD remains from other features |
| nist_ftc_11_asme1_rb_sw1802.SLDPRT | not fully decoded | Sketch3: sketch text: SolidWorks keeps the words, size and place but not the letters' shapes, so SolidCraft's own lettering can't be matched to the solid exactly |
| nist_ftc_06_asme1_sw1500_rd.SLDPRT | mismatch | no build to compare |
| nist_ftc_08_asme1_sw1500_rc.SLDPRT | mismatch | no build to compare |
| nist_ftc_09_asme1_sw1500_rd.SLDPRT | not fully decoded | Sketch30: sketch text: SolidWorks keeps the words, size and place but not the letters' shapes, so SolidCraft's own lettering can't be matched to the solid exactly |
