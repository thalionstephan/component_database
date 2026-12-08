"""
WP-8 phase 1: sensor topology from the flattened GT `.dat`.

Hermetic: tiny `.dat` excerpts are written to tmp_path in Cp1252 with CRLF, as
GT writes them. No GT-SUITE needed.
"""
import pytest

from write_results.Pipeline.Results_Extraction import sensor_topology as st

HEADER = ["|* GTSUITE [Version 2026.2]", "| ENCODING: Cp1252(1252)", "SensorConn 1 556 ",
          "<subassembly name='x'>"]


def part(i, tmpl, name):
    return f"{i} 124077031015 {tmpl} obj {name} {{11}} D1=1"


def conn(i, tmpl, frm, to, name, attrs="SENSLOC=0.5 unitDef1=25"):
    return f"{i} 048037004004 {tmpl} def {frm} {to} {name} {{5}} {attrs}"


def sensconn(i, frm, to, name, attrs="SENSLOC=0.5 unitDef1=25"):
    return conn(i, "SensorConn", frm, to, name, attrs)


def ctrl(i, frm, to):
    return conn(i, "PhantomControlConn", frm, to, i, "")


@pytest.fixture
def dat(tmp_path):
    def _write(*lines):
        p = tmp_path / "m.dat"
        p.write_bytes(("\r\n".join(HEADER + list(lines)) + "\r\n").encode("cp1252"))
        return p
    return _write


def kinds(sm):
    return [(p.sensor, p.kind) for p in sm.problems]


def test_direct_node_on_pipe(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "Pipe-1"), part(2, "SignalNode", "SN_PT_RX_P_601"),
        sensconn(3, "1.1", "2.1", "S1")))
    s = sm.sensors["PT_RX_P_601"]
    assert (s.sensor_type, s.found_via, s.node, s.node_template) == (
        "P", "direct", "SN_PT_RX_P_601", "SignalNode")
    src = s.sources[0]
    assert (src.part_name, src.part_template, src.signal, src.location, src.unit_name) == (
        "Pipe-1", "PipeRound", "1", "0.5", "bar")
    assert sm.problems == []


def test_unknown_unit_keeps_number(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "Pipe-1"), part(2, "SignalNode", "SN_PT_RX_P_601"),
        sensconn(3, "1.1", "2.1", "S1", "unitDef1=999")))
    assert sm.sensors["PT_RX_P_601"].sources[0].unit_name == "999"


def test_via_control_chain(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "Pipe-1"), part(2, "Gain", "G"), part(3, "SignalNode", "SN_TT_RX_T_602"),
        sensconn(4, "1.2", "2.1", "S1", "unitDef1=32"), ctrl(5, "2.1", "3.1")))
    s = sm.sensors["TT_RX_T_602"]
    assert s.found_via == "control" and s.calc_part == ""
    assert [x.part_name for x in s.sources] == ["Pipe-1"]


def test_calculated_level(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "P1"), part(2, "PipeRound", "P2"),
        part(3, "MathEquation", "Calc"), part(4, "SignalNode", "SN_LS_WX_L_401"),
        sensconn(5, "1.1", "3.1", "a"), sensconn(6, "2.1", "3.2", "b"),
        ctrl(7, "3.1", "4.1")))
    s = sm.sensors["LS_WX_L_401"]
    assert s.found_via == "calculated" and s.calc_part == "Calc"
    assert sorted(x.part_name for x in s.sources) == ["P1", "P2"]


def test_self_accumulator(dat):
    sm = st.build_sensor_map(dat(part(1, "Accumulator", "LT_CX_L_301")))
    s = sm.sensors["LT_CX_L_301"]
    assert s.found_via == "self" and s.sources[0].part_template == "Accumulator"
    assert sm.problems == []


def test_flow_sensor_on_pressure_loss_conn_has_adjacent_parts(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "Pipe-A"), part(2, "PipeRound", "Pipe-B"),
        conn(3, "PressureLossConn", "1.2", "2.1", "AX_F_201", ""),
        part(4, "SignalNode", "SN_FT_AX_F_201"),
        sensconn(5, "3.1", "4.1", "S", "unitDef1=79")))
    src = sm.sensors["FT_AX_F_201"].sources[0]
    assert src.part_template == "PressureLossConn"
    assert src.adjacent == ("Pipe-A", "Pipe-B")
    assert src.unit_name == "kg/s"


def test_gas_channels_are_not_a_conflict(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "Pipe-1"), part(2, "SignalNode", "SN_AT_F2_G_801"),
        sensconn(3, "1.1", "2.1", "AT_F2_G_801-H2", "unitDef1=265"),
        sensconn(4, "1.1", "9.1", "AT_F2_G_801-O2", "unitDef1=265")))
    s = sm.sensors["AT_F2_G_801"]
    assert sorted(x.channel for x in s.sources) == ["H2", "O2"]
    assert sm.problems == []


def test_conflict_between_node_trace_and_named_conn(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "Pipe-1"), part(2, "PipeRound", "Pipe-2"),
        part(3, "SignalNode", "SN_PT_RX_P_601"),
        sensconn(4, "1.1", "3.1", "S"), sensconn(5, "2.1", "9.1", "PT_RX_P_601")))
    assert ("PT_RX_P_601", "conflict") in kinds(sm)


def test_duplicate_node(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "Pipe-1"),
        part(2, "SignalNode", "SN_PT_RX_P_601"), part(3, "SignalNode", "SN_PT_RX_P_601"),
        sensconn(4, "1.1", "2.1", "S")))
    assert ("PT_RX_P_601", "duplicate") in kinds(sm)
    assert sm.sensors["PT_RX_P_601"].found_via == "direct"


def test_no_source(dat):
    sm = st.build_sensor_map(dat(part(1, "SignalNode", "SN_PT_RX_P_601")))
    assert sm.sensors["PT_RX_P_601"].found_via == "no_source"
    assert kinds(sm) == [("PT_RX_P_601", "no_source")]


def test_named_conn_only(dat):
    sm = st.build_sensor_map(dat(part(1, "PipeRound", "Pipe-1"),
                                 sensconn(2, "1.1", "9.1", "PT_RX_P_601")))
    s = sm.sensors["PT_RX_P_601"]
    assert s.found_via == "named_conn" and s.node == "" and sm.problems == []


def test_instance_prefix(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "INST%Pipe-1"), part(2, "SignalNode", "INST%SN_PT_RX_P_601"),
        sensconn(3, "1.1", "2.1", "INST%S")))
    s = sm.sensors["PT_RX_P_601"]
    assert s.instance == "INST" and s.node == "INST%SN_PT_RX_P_601"
    assert s.sources[0].part_name == "INST%Pipe-1"


def test_nested_instance_prefix(dat):
    sm = st.build_sensor_map(dat(part(1, "SignalNode", "A%B%SN_PT_RX_P_601")))
    assert sm.sensors["PT_RX_P_601"].instance == "A%B"


def test_portless_endpoint_does_not_crash(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "Pipe-1"), part(2, "SignalNode", "SN_PT_RX_P_601"),
        sensconn(3, "1", "2", "S")))
    assert sm.sensors["PT_RX_P_601"].sources[0].signal == ""


def test_control_loop_is_reported(dat):
    sm = st.build_sensor_map(dat(
        part(1, "Gain", "A"), part(2, "Gain", "B"), part(3, "SignalNode", "SN_PT_RX_P_601"),
        ctrl(4, "1.1", "2.1"), ctrl(5, "2.1", "1.1"), ctrl(6, "1.1", "3.1")))
    assert ("PT_RX_P_601", "cycle_or_depth") in kinds(sm)


def test_non_record_lines_and_three_token_names_ignored(dat):
    sm = st.build_sensor_map(dat(
        "SignalNode 3 12", "garbage line", part(1, "SignalNode", "SN_F2_L_401"),
        part(2, "SignalNode", "Pipe-1")))
    assert sm.sensors == {} and sm.problems == []


def test_sensor_types_filter(dat):
    lines = [part(1, "SignalNode", "SN_PT_RX_P_601"), part(2, "SignalNode", "SN_TT_RX_T_602")]
    sm = st.build_sensor_map(dat(*lines), sensor_types=("T",))
    assert list(sm.sensors) == ["TT_RX_T_602"]


def test_compare_with_components(dat):
    sm = st.build_sensor_map(dat(
        part(1, "SignalNode", "SN_PT_RX_P_601"), part(2, "SignalNode", "SN_TT_RX_T_602")))
    listed_only, model_only = st.compare_with_components(
        sm, [" PT_RX_P_601 ", "FT_AX_F_201", "Some valve"])
    assert listed_only == ["FT_AX_F_201"] and model_only == ["TT_RX_T_602"]


def test_dat_for_glx(tmp_path):
    glx = tmp_path / "run.glx"
    with pytest.raises(FileNotFoundError, match="run.dat"):
        st.dat_for_glx(glx)
    (tmp_path / "run.dat").write_text("x")
    assert st.dat_for_glx(glx) == tmp_path / "run.dat"


def test_sensorconn_id_repeated_per_receiver(dat):
    # GT repeats one SensorConn id once per receiver; both lines must count.
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "Pipe-1"), part(2, "SignalNode", "SN_TT_RX_T_503"),
        sensconn(3, "1.1", "9.1", "TT_RX_T_503", "unitDef1=32"),
        sensconn(3, "1.1", "2.1", "TT_RX_T_503", "unitDef1=32")))
    s = sm.sensors["TT_RX_T_503"]
    assert s.found_via == "direct" and len(s.sources) == 1


def test_suffixed_twin_with_same_trace_is_an_alias(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "Pipe-1"),
        part(2, "SignalNode", "SN_PT_RX_P_101"), part(3, "SignalNode", "SN_PT_RX_P_101-1"),
        sensconn(4, "1.1", "2.1", "S"), sensconn(5, "1.1", "3.1", "S2")))
    assert list(sm.sensors) == ["PT_RX_P_101"]
    assert sm.sensors["PT_RX_P_101"].aliases == ["SN_PT_RX_P_101-1"]
    assert sm.problems == []


def test_suffixed_twin_with_different_trace_is_a_conflict(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "Pipe-1"), part(2, "PipeRound", "Pipe-2"),
        part(3, "SignalNode", "SN_PT_RX_P_101"), part(4, "SignalNode", "SN_PT_RX_P_101-1"),
        sensconn(5, "1.1", "3.1", "S"), sensconn(6, "2.1", "4.1", "S2")))
    assert list(sm.sensors) == ["PT_RX_P_101"]
    assert sm.sensors["PT_RX_P_101"].aliases == ["SN_PT_RX_P_101-1"]
    conflicts = [p for p in sm.problems if p.kind == "conflict"]
    assert len(conflicts) == 1 and "SN_PT_RX_P_101-1" in conflicts[0].detail         and "SN_PT_RX_P_101" in conflicts[0].detail


def test_suffixed_part_without_base_stays_its_own_sensor(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "Pipe-1"), part(2, "SignalNode", "SN_PT_RX_P_101-1"),
        sensconn(3, "1.1", "2.1", "S")))
    assert list(sm.sensors) == ["PT_RX_P_101-1"] and sm.sensors["PT_RX_P_101-1"].aliases == []


def test_unit_mismatch_is_reported_not_reclassified(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "Pipe-1"), part(2, "SignalNode", "SN_TT_WX_T_607"),
        sensconn(3, "1.6", "2.1", "S", "unitDef1=79")))
    assert sm.sensors["TT_WX_T_607"].found_via == "direct"
    assert kinds(sm) == [("TT_WX_T_607", "unit_mismatch")]


def test_unit_check_skips_level_self_and_matching(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "Pipe-1"), part(2, "SignalNode", "SN_LS_WX_L_401"),
        sensconn(3, "1.1", "2.1", "S", "unitDef1=79"), part(4, "Accumulator", "PT_CX_P_301")))
    assert sm.problems == []


def test_feed_part_for_control_sensor(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "Pipe-1"), part(2, "Gain", "FeedGain"),
        part(3, "SignalNode", "SN_TT_RX_T_602"),
        sensconn(4, "1.2", "2.1", "S1", "unitDef1=32"), ctrl(5, "2.1", "3.1")))
    s = sm.sensors["TT_RX_T_602"]
    assert s.feed_part == "FeedGain"


def test_feed_part_empty_for_direct_and_calculated_node_with_sensor_inputs(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "P1"), part(2, "SignalNode", "SN_PT_RX_P_601"),
        sensconn(3, "1.1", "2.1", "S")))
    assert sm.sensors["PT_RX_P_601"].feed_part == ""


def test_calculated_feed_part_is_the_math_part(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "P1"), part(2, "PipeRound", "P2"),
        part(3, "MathEquation", "Calc"), part(4, "SignalNode", "SN_LS_WX_L_401"),
        sensconn(5, "1.1", "3.1", "a"), sensconn(6, "2.1", "3.2", "b"), ctrl(7, "3.1", "4.1")))
    assert sm.sensors["LS_WX_L_401"].feed_part == "Calc"


def test_ambiguous_feed(dat):
    sm = st.build_sensor_map(dat(
        part(1, "PipeRound", "P1"), part(2, "Gain", "A"), part(3, "Gain", "B"),
        part(4, "SignalNode", "SN_TT_RX_T_602"),
        sensconn(5, "1.1", "2.1", "S1", "unitDef1=32"), sensconn(6, "1.1", "3.1", "S2", "unitDef1=32"),
        ctrl(7, "2.1", "4.1"), ctrl(8, "3.1", "4.1")))
    s = sm.sensors["TT_RX_T_602"]
    assert s.feed_part == "" and ("TT_RX_T_602", "ambiguous_feed") in kinds(sm)
