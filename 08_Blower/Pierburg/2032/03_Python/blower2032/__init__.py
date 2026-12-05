"""Library of the Pierburg 2032 hydrogen recirculation blower automation.

Modules:
    paths       every file and folder the automation uses
    gas         ideal-gas mixture properties (density, cp, isentropic outlet temperature)
    gtc_reader  read data arrays (maps, XYZ tables) from a .gtc compound
    gtc_edit    exact, checked text edits of GT XML (used by build_r1.py / build_r2.py)
    glx_reader  read case results and time plots from a .glx result database (no GT licence)
    gt_session  locate the GT-SUITE installation
    gt_cli      licence queries, speed gain and compound patch used by the CLI runner
    suites      test suites and their case tables
    report      accuracy report (report.html, summary.csv)
"""
