# -*- coding: utf-8 -*-
"""
호칭박스 — 기사 전문에서 지정발언자의 '호칭별 기간'을 찾는다.

입력자료(발언문단/발언문장)를 만들 때, 기사 날짜에 맞지 않는 호칭을 쓰지 않도록
미리 호칭과 그 사용 기간을 파악하는 데 쓴다.

배포 방법: 매직박스와 같다 (Streamlit Cloud 등).  로컬 테스트: streamlit run app.py
"""
import os
import re
import time
import pandas as pd
import streamlit as st
import hobox_core as hc
import mangra as mg
import access

st.set_page_config(page_title="호칭박스", layout="wide")
USER = access.require_access("hobox")      # 로그인하지 않았으면 여기서 멈춘다
HERE = os.path.dirname(os.path.abspath(__file__))


@st.cache_data
def default_seed():
    with open(os.path.join(HERE, "default_titles.csv"), encoding="utf-8-sig") as f:
        return f.read()


def merge_files(files):
    """업로드된 여러 파일을 열 이름 기준으로 합친다(URL이 같은 기사는 한 번만)."""
    header, rows, seen, msgs = None, [], set(), []
    for f in files:
        try:
            h, data = hc.read_table(f.getvalue(), f.name)
            hc._read_cols(h)
        except Exception as e:
            msgs.append(f"{f.name}: 읽지 못했습니다 ({e}). 날짜·전문·제목 열이 있는지 확인하세요.")
            continue
        if header is None:
            header = h
        idx = {n: i for i, n in enumerate(h)}
        for r in data:
            r = r + [""] * (len(h) - len(r))
            row = [r[idx[n]] if n in idx else "" for n in header]
            if "URL" in header:
                u = row[header.index("URL")]
                if u and u in seen:
                    continue
                seen.add(u)
            rows.append(row)
        msgs.append(f"{f.name}: {len(data):,}건")
    return header, rows, msgs


def period_tag(files, header, rows):
    """출력 파일명에 붙일 기간 표시. 올린 파일 이름의 'YYYYMMDD-YYYYMMDD'를 우선 쓰고(여러 개면 가장 이른 시작일~가장 늦은 마침일),
    파일 이름에 없으면 기사 날짜 열의 처음~마지막 날짜를 쓴다."""
    st_, en_ = [], []
    for f in files:
        for a, b in re.findall(r"(\d{8})\s*[-~_\u2013]\s*(\d{8})", f.name):
            st_.append(a); en_.append(b)
    if st_:
        return f"{min(st_)}-{max(en_)}"
    try:
        di = header.index("날짜") if "날짜" in header else header.index("일자")
        ds = []
        for r in rows:
            m = re.search(r"(\d{4})\D?(\d{2})\D?(\d{2})", str(r[di]))
            if m:
                ds.append("".join(m.groups()))
        if ds:
            return f"{min(ds)}-{max(ds)}"
    except Exception:
        pass
    return ""


def fname(prefix, name, period, ext):
    return f"{prefix}_{name}{(' ' + period) if period else ''}.{ext}"


def to_df(header, rows):
    return pd.DataFrame(rows, columns=header)


st.title("호칭박스")
st.caption("기사 전문에서 지정발언자의 호칭별 사용 기간을 찾습니다. "
           "근거는 [이름+호칭]이 말하는 사람으로 쓰이고, 같은 문장에 큰따옴표 인용이 있는 경우만 씁니다.")

# ── 입력 ──
with st.sidebar:
    st.header("1. 입력")
    files = st.file_uploader("기사 전문 파일 (csv/xlsx, 여러 개 가능)", type=["csv", "xlsx"], accept_multiple_files=True)
    name = st.text_input("지정발언자 성명(풀네임)", placeholder="예: 고민정")
    minart = st.number_input("호칭별 최소 기사 수", min_value=1, max_value=20, value=3,
                             help="이보다 적게 나온 호칭은 표에서 뺍니다.")
    gap = st.number_input("외톨이 1건 판정 일수", min_value=7, max_value=365, value=60,
                          help="같은 호칭의 다른 날짜와 이 일수보다 더 떨어진 1건은 배제합니다. ('전 ○○'는 3배)")
    auto_end = st.text_input("끝말로 자동 선정할 호칭 (쉼표로 구분, 선택)", placeholder="예: 대표, 의장, 위원장",
                             help="예시 리스트에 없는 호칭 후보 중, 이 끝말로 끝나는 것을 2단계에서 직접 체크하지 않아도 자동으로 채택해 3단계 결과에 넣습니다. 띄어쓰기는 무시하고 글자가 그대로 끝에 오는지 봅니다. 예) '의장'은 국회의장·부의장·수석부의장을 모두 포함하고, '부의장'은 부의장·수석부의장만 포함합니다.")
    with st.expander("예시 호칭 리스트 (고쳐 쓸 수 있음)"):
        st.caption("1열=호칭, 3열=변형(쉼표로 구분). '전 의원, 전 대표…' 줄은 참고용입니다. "
                   "아래 칸을 직접 고치거나, 같은 형식의 CSV를 올리세요.")
        up = st.file_uploader("예시 리스트 CSV", type=["csv"], key="seed_up")
        seed_default = up.getvalue().decode("utf-8-sig") if up else default_seed()
        seed_text = st.text_area("예시 리스트", value=seed_default, height=300, key=f"seed_{bool(up)}")
    run = st.button("분석 시작", type="primary", disabled=not (files and name.strip()))

if run:
    header, rows, msgs = merge_files(files)
    if header is None:
        st.error("읽을 수 있는 파일이 없습니다.\n\n" + "\n".join(msgs))
        st.stop()
    t0 = time.time()
    with st.spinner("분석 중입니다…"):
        res = hc.analyze(header, rows, name.strip(), seed_text, minart=int(minart), isolated_gap=int(gap))
    if "error" in res:
        st.error(res["error"])
        st.stop()
    st.session_state.update(res=res, header=header, rows=rows, msgs=msgs, name=name.strip(), seed=seed_text,
                            minart=int(minart), gap=int(gap), final=None, secs=time.time() - t0, keep_iso=[], adopted=[],
                            period=period_tag(files, header, rows))
    ends = [e.strip().replace(" ", "") for e in auto_end.split(",") if e.strip()]
    auto = [r[1] for r in res["t2"] if ends and r[1].replace(" ", "").endswith(tuple(ends))]
    if auto:
        with st.spinner("끝말로 고른 호칭을 반영해 다시 계산 중입니다…"):
            st.session_state["final"] = hc.analyze(header, rows, name.strip(), seed_text, minart=int(minart),
                                                   adopted=auto, isolated_gap=int(gap))
        st.session_state["adopted"] = auto

res = st.session_state.get("res")
if not res:
    st.info("왼쪽에서 기사 전문 파일과 성명을 입력하고 [분석 시작]을 누르세요.")
    st.markdown("""
**사용 순서**
1. 기사 전문 파일을 올리고 성명을 입력합니다. (열 이름: 날짜 또는 일자, 전문 또는 본문, 제목, URL)
2. **1단계**: 예시 리스트에 있는 호칭의 시작일·종료일을 봅니다. 현직과 '전(前)'은 따로 나옵니다.
3. **2단계**: 예시에 없는데 기사에서 찾은 호칭 후보를 보고, 쓸 것에 체크합니다.
4. **3단계**: [선택한 호칭 반영]을 누르면 채택한 호칭까지 넣어 다시 계산합니다.
5. 엑셀로 내려받습니다.
""")
    st.stop()

s = res["stats"]
st.success(f"{res['name']} 언급 기사 {s['mentions']:,}건 ({s['first']} ~ {s['last']}) · "
           f"호칭이 잡힌 {s['caught']:,}건 중 인용문 문장 {s['used']:,}건을 근거로 썼습니다. "
           f"({st.session_state['secs']:.0f}초)")
with st.expander("읽은 파일"):
    st.write("\n".join(st.session_state["msgs"]))

# ── 1단계 ──
st.header("1단계. 예시 호칭의 기간")
st.caption("시작일·종료일은 그 호칭이 인용문 문장에 처음·마지막으로 나온 날짜입니다. 호칭이 실제로 시작·종료된 날과는 며칠 어긋날 수 있습니다.")
df1 = pd.DataFrame(res["t1"], columns=res["T1"])
st.dataframe(df1, width="stretch", hide_index=True)
_cur = st.session_state.get("final") or res
if _cur["t3"] or st.session_state.get("keep_iso"):
    with st.expander(f"배제된 외톨이 1건 ({len(_cur['t3'])}건) — 필요한 것은 선택해서 호칭 목록에 포함할 수 있습니다"):
        st.caption("앞뒤 기사와 멀리 떨어져 혼자 나온 1건이라 구간에서 뺀 것입니다. 실제로 쓴 호칭이라고 판단되면 '선정'에 체크하고 아래 버튼을 누르세요. "
                   "선택한 건은 시작일과 종료일이 같은 1건짜리 구간으로 1단계·3단계 표에 들어갑니다. (이미 포함한 것은 목록에서 사라집니다)")
        if st.session_state.get("keep_iso"):
            st.write("직접 포함한 외톨이: " + ", ".join(f"{h} {d}" for h, d in st.session_state["keep_iso"]))
        if _cur["t3"]:
            _d3 = pd.DataFrame(_cur["t3"], columns=_cur["T3"])
            _d3.insert(0, "선정(O/X)", False)
            _ed3 = st.data_editor(_d3, width="stretch", hide_index=True, key="iso_editor",
                                  disabled=[c for c in _d3.columns if c != "선정(O/X)"],
                                  column_config={"선정(O/X)": st.column_config.CheckboxColumn("선정", default=False)})
            _pick = _ed3.loc[_ed3["선정(O/X)"], ["호칭", "날짜"]].values.tolist()
            if st.button("선택한 외톨이를 포함하여 다시 계산", disabled=not _pick, key="iso_go"):
                _keep = [list(x) for x in st.session_state.get("keep_iso", [])] + [[h, str(d)] for h, d in _pick]
                with st.spinner("다시 계산 중입니다…"):
                    st.session_state["final"] = hc.analyze(st.session_state["header"], st.session_state["rows"],
                                                           st.session_state["name"], st.session_state["seed"],
                                                           minart=st.session_state["minart"],
                                                           adopted=st.session_state.get("adopted", []),
                                                           isolated_gap=st.session_state["gap"], keep_iso=_keep)
                    st.session_state["keep_iso"] = _keep
                st.rerun()

# ── 2단계 ──
st.header("2단계. 예시에 없는 호칭 후보")
if not res["t2"]:
    st.write("예시에 없는 호칭 후보가 없습니다.")
    adopted = []
else:
    st.caption("쓸 호칭에 체크하세요. '비정치 직종'으로 표시된 것은 동명이인이거나 경력 소개일 수 있습니다.")
    df2 = pd.DataFrame(res["t2"], columns=res["T2"])
    df2["선정(O/X)"] = False
    edited = st.data_editor(df2, width="stretch", hide_index=True,
                            disabled=[c for c in df2.columns if c != "선정(O/X)"], key="cand_editor",
                            column_config={"선정(O/X)": st.column_config.CheckboxColumn("선정", default=False)})
    adopted = edited.loc[edited["선정(O/X)"], "호칭"].tolist()
    if st.button("선택한 호칭 반영하여 다시 계산", disabled=not adopted):
        with st.spinner("다시 계산 중입니다…"):
            st.session_state["final"] = hc.analyze(st.session_state["header"], st.session_state["rows"],
                                                   st.session_state["name"], st.session_state["seed"],
                                                   minart=st.session_state["minart"], adopted=adopted,
                                                   isolated_gap=st.session_state["gap"],
                                                   keep_iso=st.session_state.get("keep_iso", []))
            st.session_state["adopted"] = adopted

# ── 3단계 ──
final = st.session_state.get("final")
shown = final or res
if final:
    st.header("3단계. 채택한 호칭을 반영한 결과")
    st.caption("채택: " + ", ".join(st.session_state.get("adopted", [])))
    st.dataframe(pd.DataFrame(final["t1"], columns=final["T1"]), width="stretch", hide_index=True)

st.download_button("엑셀로 내려받기", data=hc.build_xlsx(shown),
                   file_name=fname("호칭별_기간", res["name"], st.session_state.get("period", ""), "xlsx"),
                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ── 호칭 망라 목록 ──
st.header("호칭 망라 목록 (성명 뒤에 나온 호칭 전부)")
st.caption("지정발언자 성명 바로 뒤에 나온 호칭을 빠짐없이 모아 같은 직책 후보끼리 묶어 보여 줍니다. "
           "'인용문 문장 기준'은 매직박스가 발언을 찾는 근거와 같은 조건(호칭 뒤 조사 + 큰따옴표 인용)이고, '전체 기준'은 인용문이 없는 문장까지 포함한 참고용입니다. "
           "성명 앞에 나온 호칭은 인용문 호칭이 아니므로 3번 시트에 따로 모읍니다. 예시 리스트와 2단계에서 채택한 호칭의 끝말도 인식에 반영하므로, 호칭을 더 채택한 뒤에는 이 버튼을 다시 눌러 목록을 새로 만드세요. 묶음(수정) 칸은 직접 고쳐 쓰시라는 칸입니다.")
if st.button("망라 목록 만들기", key="mg_go"):
    with st.spinner("만드는 중입니다…"):
        st.session_state["mg"] = mg.analyze_mangra(st.session_state["header"], st.session_state["rows"], st.session_state["name"],
                                                    st.session_state["seed"], st.session_state.get("adopted", []))
mgr = st.session_state.get("mg")
if mgr:
    st.success(f"{mgr['name']} 언급 기사 {mgr['articles']:,}건에서 직책 묶음 {len(mgr['rows'])}개를 찾았습니다.")
    st.dataframe(pd.DataFrame(mgr["rows"], columns=mgr["T"]), width="stretch", hide_index=True)
    st.markdown("**호칭 입력창용 한 줄** (인용문 문장이 있는 묶음의 표기 변형 전체, 쉼표 뒤 공백 없음). 엑셀의 1번 시트 L열 맨 아래에도 들어 있습니다.")
    st.code(mg.variant_line(mgr), language=None)
    with st.expander(f"성명 앞에 나온 호칭 ({len(mgr['pre'])}개, 인용문 호칭 아님)"):
        st.dataframe(pd.DataFrame(mgr["pre"], columns=mgr["PT"]), width="stretch", hide_index=True)
    st.download_button("망라 목록 엑셀로 내려받기", data=mg.mangra_xlsx(mgr), key="mg_x",
                       file_name=fname("호칭_망라목록", mgr["name"], st.session_state.get("period", ""), "xlsx"),
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ── 동성 동호칭 타인 기사 ──
st.header("동성 동호칭 타인이 나온 기사")
st.caption("지정발언자와 성이 같고 이름이 다른 사람이 정치 호칭과 함께 나온 기사를 찾습니다. 이런 기사에서는 \"김 의원은\"처럼 성+호칭만 "
           "쓴 발언이 지정발언자의 것인지 확인해야 합니다. 이 목록의 CSV를 매직박스에 올리면, 목록에 없는 기사의 풀네임 확인 표시가 사라집니다.")
fam = st.text_area("겸직 계열 호칭 (쉼표로 구분, 고쳐 쓸 수 있음)", value=hc.FAMILY_DEFAULT, height=100, key="fam_titles")
extra = st.text_input("직접 추가할 같은 성의 타인 (쉼표로 구분, 선택)", key="fam_extra", placeholder="예: 김웅  (외자 이름은 자동으로 잡히지 않으므로 여기에 적습니다)")
if st.button("동성 동호칭 기사 찾기"):
    with st.spinner("찾는 중입니다…"):
        st.session_state["same"] = hc.find_same_surname(st.session_state["header"], st.session_state["rows"],
                                                       st.session_state["name"], fam, extra)
same = st.session_state.get("same")
if same:
    if "error" in same:
        st.error(same["error"])
    else:
        st.success(f"전체 {same['total']:,}건 중 {same['n_articles']:,}건의 기사에 같은 성의 다른 사람이 나옵니다. (타인 {len(same['summ'])}명)")
        st.dataframe(pd.DataFrame(same["summ"], columns=same["TS"]), width="stretch", hide_index=True)
        with st.expander("기사 목록"):
            st.dataframe(pd.DataFrame(same["rows"], columns=same["T"]), width="stretch", hide_index=True)
        c1, c2 = st.columns(2)
        c1.download_button("엑셀로 내려받기 (보기용)", data=hc.same_xlsx(same), key="same_x",
                           file_name=fname("동성동호칭_타인_기사", st.session_state["name"], st.session_state.get("period", ""), "xlsx"),
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        c2.download_button("CSV로 내려받기 (매직박스에 올리는 용)", data=hc.same_csv(same), key="same_c",
                           file_name=fname("동성동호칭_타인_기사", st.session_state["name"], st.session_state.get("period", ""), "csv"), mime="text/csv")
