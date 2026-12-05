"""Create a standalone native SOL quantity reconciliation from an authorized CSV.

Runs entirely offline. No wallets, APIs, prices or third-party packages.
Run "python3 pilot.py --help" for arguments. See docs/pilot-format.txt for the schema.
"""
import argparse
import csv
from datetime import datetime, timezone
from html import escape
from pathlib import Path
import re
import sys

BASE = 10**9
LIMIT = 2**64 - 1
COLUMNS = ["sequence", "timestamp_utc", "reference", "delta_lamports", "fee_lamports"]


def parse_amount(value, *, signed, field):
    pattern = r"-?[0-9]{1,20}" if signed else r"[0-9]{1,20}"
    if not isinstance(value, str) or not re.fullmatch(pattern,value) or abs(int(value)) > LIMIT:
        raise ValueError(f"{field} 항목에는 범위 안의 정수 lamport 수량을 입력하세요.")
    return int(value)


def sol_balance(value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{1,12}(\.[0-9]{1,9})?",value):
        raise ValueError("시작·종료 SOL 잔액에는 소수 9자리 이하의 음수 아닌 수량이 필요합니다.")
    head,_,frac=value.partition(".")
    n=int(head)*BASE+int((frac+"000000000")[:9])
    if n>LIMIT:
        raise ValueError("SOL 잔액이 허용 범위를 넘습니다.")
    return n


def utc(s):
    if not isinstance(s,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z",s):
        raise ValueError("기간과 거래 시각은 UTC ISO 형식이어야 합니다. 예시 2026-11-01T00:00:00Z")
    try:
        return datetime.strptime(s,"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        raise ValueError("올바르지 않은 UTC 날짜나 시각입니다.") from None


def pretty(n, signed=False):
    prefix="−" if n<0 else "+" if n>0 and signed else ""
    whole,decs=divmod(abs(n),BASE)
    return prefix+f"{whole:,}"+(("."+f"{decs:09d}".rstrip("0")) if decs else "")


def label(s, field):
    if not isinstance(s,str) or not s.strip() or len(s)>180 or any(ord(ch)<32 for ch in s):
        raise ValueError(f"{field} 항목에는 줄바꿈 없는 짧은 텍스트가 필요합니다.")
    return s.strip()


def reconcile(stream, opening_sol, closing_sol, start, until):
    """Check sequence, duplicate references, running quantity and independent close."""
    begin,stop=utc(start),utc(until)
    if begin>=stop:
        raise ValueError("종료 시각은 시작 시각보다 나중이어야 합니다.")
    opening,closing=sol_balance(opening_sol),sol_balance(closing_sol)
    balance=opening
    previous=begin
    gross=fees=0
    rows=[]
    seen=set()
    reader=csv.DictReader(stream, strict=True)
    if reader.fieldnames != COLUMNS:
        raise ValueError("CSV 첫 줄에는 다음 열 이름이 순서대로 필요합니다. "+", ".join(COLUMNS))
    for i,r in enumerate(reader,1):
        if i>5000:
            raise ValueError("파일당 5,000건을 초과합니다.")
        if None in r or any(r[k] is None for k in COLUMNS):
            raise ValueError(f"거래 {i}번의 열 개수가 맞지 않습니다.")
        if parse_amount(r["sequence"],signed=False,field="sequence")!=i:
            raise ValueError(f"거래 순번이 이어지지 않습니다. {i}번을 확인하세요.")
        t=utc(r["timestamp_utc"])
        if not begin<=t<stop or t<previous:
            raise ValueError(f"거래 {i}번 시각이 기간 밖이거나 날짜순이 아닙니다.")
        ref=label(r["reference"],"reference")
        if ref in seen:
            raise ValueError(f"거래 {i}번의 참조 번호가 중복됩니다.")
        seen.add(ref)
        delta=parse_amount(r["delta_lamports"],signed=True,field="delta_lamports")
        fee=parse_amount(r["fee_lamports"],signed=False,field="fee_lamports")
        balance+=delta
        if not 0<=balance<=LIMIT:
            raise ValueError(f"거래 {i}번 직후 잔액이 허용 범위를 벗어납니다.")
        gross+=delta+fee
        fees+=fee
        rows.append((i,t.strftime("%m-%d %H:%M:%S"),ref,delta+fee,-fee,delta,balance))
        previous=t
    if balance!=closing:
        raise ValueError(f"종료 잔액 불일치. 입력 {pretty(closing)} SOL, 계산 {pretty(balance)} SOL. 보고서를 생성하지 않았습니다.")
    return dict(opening=opening,closing=closing,gross=gross,fees=fees,net=closing-opening,
                start=start,until=until,rows=rows)


def render(data,name,fictional=False):
    title=escape(label(name,"팀 이름"))
    pill="가상 거래 예시 · 실제 거래 기록이 아닙니다" if fictional else "고객 제공 자료 · 내부 검토용"
    prefix="""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>운영 지갑 SOL 검산표</title><style>
*{box-sizing:border-box}body{margin:0;background:#f3f2ea;color:#172f35;font-family:system-ui,sans-serif;line-height:1.55}main{max-width:1040px;margin:2.5rem auto;background:#fffdf8;border:1px solid #d7dbcd;padding:clamp(1rem,4vw,3rem)}header{border-top:6px solid #163f39;padding-top:1rem}.eyebrow,.ok,th{font-size:.78rem;font-weight:700;color:#335a51}.eyebrow{letter-spacing:.03em}h1{font-size:clamp(2rem,5vw,3.4rem);line-height:1.15;margin:.7rem 0 .5rem}h2{font-size:1.1rem;margin:1.8rem 0 .5rem}.tag{display:inline-block;padding:.2rem .6rem;border-radius:4px;background:#f3e8c8;color:#674719;font-size:.82rem}.numbers{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));background:#e8f0e6;margin:1.5rem 0 1rem}.metric{padding:1rem}.metric b{display:block;font-size:clamp(1.15rem,2.5vw,1.7rem);overflow-wrap:anywhere;font-variant-numeric:tabular-nums}.small,footer{font-size:.83rem;color:#435854}.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:.81rem;font-variant-numeric:tabular-nums}th,td{padding:.6rem .35rem;text-align:right;border-bottom:1px solid #dce0d7;white-space:nowrap}td:first-child,th:first-child,th:nth-child(2),td:nth-child(2),th:nth-child(3),td:nth-child(3){text-align:left}td:nth-child(3){max-width:170px;white-space:normal;overflow-wrap:anywhere}footer{border-top:1px solid #bac7bb;margin-top:2rem;padding-top:1rem}p{margin:.5rem 0}
@media(max-width:640px){main{margin:0}.numbers{grid-template-columns:1fr}.metric{padding:.5rem 1rem}}
@media print{@page{size:A4 landscape;margin:12mm}body,main{background:white}main{margin:0;border:0;max-width:none;padding:0}.numbers{grid-template-columns:repeat(3,1fr)}.scroll{overflow:visible}tr,.numbers{break-inside:avoid}thead{display:table-header-group}th,td{padding:4px;font-size:9pt}}
</style><main><header><div class="eyebrow">운영 기록 &nbsp; / &nbsp; SOL 수량 대조</div>"""
    rows="".join("<tr><td>"+str(i)+"</td><td>"+t+"</td><td>"+escape(ref)+"</td>"+
                 "".join("<td>"+pretty(v,signed=a<3)+"</td>" for a,v in enumerate((gross,fee,delta,bal)))+
                 "</tr>" for i,t,ref,gross,fee,delta,bal in data["rows"])
    if not rows:
        rows='<tr><td colspan="7">제공된 거래 행이 없습니다.</td></tr>'
    metrics=[("시작 잔액",data["opening"]),("기간 순증감",data["net"]),("종료 잔액",data["closing"])]
    cells="".join(f'<div class="metric">{t}<b>{pretty(n,t=="기간 순증감")} SOL</b></div>' for t,n in metrics)
    return prefix + f"""<h1>운영 지갑 SOL 검산표</h1><p>{title}</p><p class="small">UTC {data['start']} 이상 · {data['until']} 미만</p><span class="tag">{pill}</span></header>
<div class="numbers">{cells}</div><p class="ok">수량 검산 일치 · 제공된 거래 {len(data['rows'])}건</p>
<p>수수료를 되돌려 더한 잔액 이동은 <b>{pretty(data['gross'],True)} SOL</b>입니다. 이 주소가 부담한 네트워크 수수료는 <b>{pretty(data['fees'])} SOL</b>이므로, 두 금액의 차이는 기간 순증감 <b>{pretty(data['net'],True)} SOL</b>과 같습니다.</p>
<h2>거래별 근거</h2><p class="small">수량 단위는 SOL입니다. 각 행의 잔액 이동과 음수로 표시된 수수료를 더하면 순증감이 됩니다.</p>
<div class="scroll"><table><thead><tr><th>순번</th><th>시각 (UTC)</th><th>거래 참조</th><th>잔액 이동</th><th>수수료</th><th>순증감</th><th>거래 후 잔액</th></tr></thead><tbody>{rows}</tbody></table></div>
<h2>대상과 한계</h2><p>한 주소에 직접 보관한 SOL만 집계합니다. 토큰, 래핑된 SOL, 스테이킹 계정과 다른 주소의 잔액은 제외됩니다. 입출금, 내부 이체, 스왑 등을 구별하지 않으며 잔액 이동이 곧 소득이라는 뜻은 아닙니다.</p>
<p>제공된 시작·종료 잔액과 거래 행을 오프라인에서 대조했습니다. 블록체인과 독립적으로 대조하지 않았으므로 서로 상쇄되는 누락이나 입력 자료의 진위는 검출하지 못합니다.</p>
<footer>운영팀 내부 확인용입니다. 법정 회계, 감사 또는 세금 신고용 의견을 제공하지 않습니다.</footer></main></html>"""


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv",type=Path,help="authorized UTF-8 CSV")
    p.add_argument("--opening-sol",required=True)
    p.add_argument("--closing-sol",required=True)
    p.add_argument("--from",dest="start",required=True,help="UTC ISO, inclusive")
    p.add_argument("--until",required=True,help="UTC ISO, exclusive")
    p.add_argument("--label",required=True,help="organization-approved report label")
    p.add_argument("--fictional",action="store_true",help="mark every report as fictional")
    p.add_argument("--out",required=True,type=Path,help="local output .html")
    a=p.parse_args(argv)
    try:
        if a.out.suffix.lower()!=".html" or a.csv.resolve()==a.out.resolve():
            raise ValueError("다른 이름의 .html 출력 파일을 지정하세요.")
        with a.csv.open(encoding="utf-8-sig",newline="") as f:
            result=reconcile(f,a.opening_sol,a.closing_sol,a.start,a.until)
        body=render(result,a.label,a.fictional)
        # Refuse to overwrite older output or leave stale files looking newly validated.
        with a.out.open("x",encoding="utf-8") as f:
            f.write(body)
    except (OSError,ValueError,UnicodeError,csv.Error) as e:
        print(f"검산 중단 — {e}",file=sys.stderr)
        return 2
    print(f"검산 완료 · {len(result['rows'])}건 · {a.out}")
    return 0


if __name__=="__main__":
    raise SystemExit(main())
