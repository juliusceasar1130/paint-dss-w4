import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
import datetime
import re
import os
import shutil

source_path = r'C:\Users\julius\Desktop\作息\作息\2026每周生产计划V2.xlsx'
output_dir = r'output'
output_file = os.path.join(output_dir, '2026每日作息与产量计划表.xlsx')
desktop_copy = r'C:\Users\julius\Desktop\作息\作息\2026每日作息与产量计划表.xlsx'

os.makedirs(output_dir, exist_ok=True)

wb_src = openpyxl.load_workbook(source_path, data_only=True)

def sheet_sort_key(name):
    # 修订号兼容三种写法：KW35 (2) 括号、KW47.2 点号（V2 新式）、KW-N 子周次用连字符
    m = re.match(r'KW(\d+)(?:-(\d+))?(?:\s*\(([0-9]+)\))?(?:\.(\d+))?', name)
    if not m:
        return (999, 0, 0)
    w1 = int(m.group(1))
    w2 = int(m.group(2)) if m.group(2) else w1
    rev = max(int(m.group(3)) if m.group(3) else 0,
              int(m.group(4)) if m.group(4) else 0)
    return (w1, w2, rev)

kw_sheets = sorted([s for s in wb_src.sheetnames if s.startswith('KW')], key=sheet_sort_key)

def clean_num(val, default=0.0):
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s or s.upper() in ['PF', '停产', '/', '-', 'NONE', 'NAN', '#DIV/0!', '#VALUE!']:
        return default
    try:
        return float(s)
    except ValueError:
        return default

def get_raw_str(val):
    if val is None:
        return ''
    return str(val).strip()

records = {} # date_str -> dict
sheet_audit = []

weekday_names = {
    0: '星期一', 1: '星期二', 2: '星期三', 3: '星期四',
    4: '星期五', 5: '星期六', 6: '星期日'
}

weekday_keywords = {
    '星期一': ['周一', '星期一', '周1', '一、', '1、周一', '本周'],
    '星期二': ['周二', '星期二', '周2', '2、周二', '二、', '周一至', '周一、', '周一二', '本周'],
    '星期三': ['周三', '星期三', '周3', '3、周三', '三、', '周一至', '周一、', '周一三', '本周'],
    '星期四': ['周四', '星期四', '周4', '4、周四', '四、', '周一至', '周四五', '本周'],
    '星期五': ['周五', '星期五', '周5', '5、周五', '五、', '周一至', '周四五', '本周'],
    '星期六': ['周六', '星期六', '周6', '6、周六', '六、', '周六至', '周六日', '本周'],
    '星期日': ['周日', '星期日', '周7', '7、周日', '日、', '周六至', '周六日', '周天', '本周']
}

def remark_covers_weekday(text, wday_str):
    if not text:
        return False
    kws = weekday_keywords.get(wday_str, [])
    return any(k in text for k in kws)

for sheet_name in kw_sheets:
    ws = wb_src[sheet_name]
    
    # 1. Date row & columns
    date_row = None
    date_cols = {}
    for r in range(1, 10):
        found = {}
        for c in range(4, ws.max_column + 1):
            v = ws.cell(r, c).value
            if isinstance(v, (datetime.datetime, datetime.date)):
                d = v.date() if isinstance(v, datetime.datetime) else v
                found[c] = d
        if len(found) >= 4:
            date_row = r
            date_cols = found
            break
            
    if not date_row:
        continue
        
    shift_row = date_row + 1
    
    # 2. Dynamic Anchors
    anchors = {}
    cpa3_block = None
    meb_block = None
    cpa2_block = None
    
    for r in range(1, min(80, ws.max_row + 1)):
        c1 = str(ws.cell(r, 1).value or '').strip().replace('\n', ' ')
        c2 = str(ws.cell(r, 2).value or '').strip().replace('\n', ' ')
        c3 = str(ws.cell(r, 3).value or '').strip().replace('\n', ' ')
        full = f"{c1} | {c2} | {c3}"
        
        if '综合作息' in full and '综合作息' not in anchors:
            anchors['综合作息'] = r
        elif '综合班次' in c1 and '综合班次' not in anchors:
            anchors['综合班次'] = r
        elif '生产班次' in c1 and '生产班次' not in anchors:
            anchors['生产班次'] = r
        elif 'MEB' in full and '专线' in full and 'MEB_专线' not in anchors:
            anchors['MEB_专线'] = r
        elif 'Mix' in full and '混线' in full and 'Mix_混线' not in anchors:
            anchors['Mix_混线'] = r
        elif 'PP上线口' in full and 'PP上线口' not in anchors:
            anchors['PP上线口'] = r
        elif 'PP下线口' in full and 'PP下线口' not in anchors:
            anchors['PP下线口'] = r
        elif ('备注' in full or 'Remark' in full) and 'Remark' not in anchors and r < 20:
            anchors['Remark'] = r
            
        if ('CPA3+MEB' in full or 'CPA2 Total' in full) and r >= 18:
            for sub_r in range(r, r+5):
                sub_c3 = str(ws.cell(sub_r, 3).value or '').strip()
                if '进车' in sub_c3 and 'Total_进车' not in anchors:
                    anchors['Total_进车'] = sub_r
                if '出车' in sub_c3 and 'Total_出车' not in anchors:
                    anchors['Total_出车'] = sub_r

        if 'CPA3部分' in full and not cpa3_block:
            cpa3_block = r
            for sub_r in range(r, r+8):
                sub_c2 = str(ws.cell(sub_r, 2).value or '').strip()
                sub_c3 = str(ws.cell(sub_r, 3).value or '').strip()
                if ('进车' in sub_c2 or '进车' in sub_c3) and 'CPA3_进车' not in anchors and '日班' not in sub_c2 and 'Pro' not in sub_c2:
                    anchors['CPA3_进车'] = sub_r
                if ('出车' in sub_c2 or '出车' in sub_c3) and 'CPA3_出车' not in anchors and 'Audi' not in sub_c2 and 'ePro' not in sub_c2:
                    anchors['CPA3_出车'] = sub_r

        if 'MEB部分' in full and not meb_block:
            meb_block = r
            
        if 'CPA2部分' in full and not cpa2_block:
            cpa2_block = r

    # Remark columns
    remark_cols = {}
    if 'Remark' in anchors:
        r_rem = anchors['Remark']
        for c in range(2, ws.max_column + 1):
            val = ws.cell(r_rem, c).value
            if val is not None and str(val).strip():
                remark_cols[c] = str(val).strip()

    # CPA2 布局精确定位 (P1 修复)
    cpa2_l1 = cpa2_l5 = None
    if cpa2_block:
        for rr in range(cpa2_block, cpa2_block + 14):
            c2_txt = str(ws.cell(rr, 2).value or '').strip()
            if 'L1上线' in c2_txt and cpa2_l1 is None:
                cpa2_l1 = rr
            elif 'L5下线' in c2_txt and cpa2_l5 is None:
                cpa2_l5 = rr

    sheet_extracted_dates = []

    for c, d in sorted(date_cols.items()):
        d_str = d.strftime('%Y-%m-%d')
        wday_str = weekday_names[d.weekday()]
        sheet_extracted_dates.append(d_str)
        c_day = c
        c_mid = c + 1
        
        # 1. 综合作息
        r_gen = anchors.get('综合作息')
        raw_day = ws.cell(r_gen, c_day).value if r_gen else None
        raw_mid = ws.cell(r_gen, c_mid).value if r_gen else None
        gen_day_h = clean_num(raw_day)
        gen_mid_h = clean_num(raw_mid)
        raw_status = f"{get_raw_str(raw_day)} / {get_raw_str(raw_mid)}"
        
        # 班次标签行（综合班次 Shift = 日/中 标签，生产班次 Shift = A/B 班组）
        r_zy = anchors.get('综合班次')
        zy_day = get_raw_str(ws.cell(r_zy, c_day).value) if r_zy else ''
        zy_mid = get_raw_str(ws.cell(r_zy, c_mid).value) if r_zy else ''
        r_prod = anchors.get('生产班次')
        prod_shift = get_raw_str(ws.cell(r_prod, c_day).value) if r_prod else ''
        # 分班次表中班行用中班列值（A/B 轮换：日班行与中班行可能不同，如 日A/中B）
        prod_shift_mid = get_raw_str(ws.cell(r_prod, c_mid).value) if r_prod else ''
        
        # 2. 分条线作息
        r_meb_line = anchors.get('MEB_专线')
        meb_day_h = clean_num(ws.cell(r_meb_line, c_day).value) if r_meb_line else 0.0
        meb_mid_h = clean_num(ws.cell(r_meb_line, c_mid).value) if r_meb_line else 0.0
        
        r_mix_line = anchors.get('Mix_混线')
        mix_day_h = clean_num(ws.cell(r_mix_line, c_day).value) if r_mix_line else 0.0
        mix_mid_h = clean_num(ws.cell(r_mix_line, c_mid).value) if r_mix_line else 0.0
        
        r_pp_in = anchors.get('PP上线口')
        pp_in_day_h = clean_num(ws.cell(r_pp_in, c_day).value) if r_pp_in else 0.0
        pp_in_mid_h = clean_num(ws.cell(r_pp_in, c_mid).value) if r_pp_in else 0.0
        
        r_pp_out = anchors.get('PP下线口')
        pp_out_day_h = clean_num(ws.cell(r_pp_out, c_day).value) if r_pp_out else 0.0
        pp_out_mid_h = clean_num(ws.cell(r_pp_out, c_mid).value) if r_pp_out else 0.0
        
        # 3. 备注 Remark
        rem_text = ''
        if remark_cols:
            matching_cols = [col_idx for col_idx in remark_cols if col_idx <= c_day]
            if matching_cols:
                rem_text = remark_cols[max(matching_cols)]
            else:
                rem_text = remark_cols[min(remark_cols)]
                
        # 4. 产量 (进出车)
        # CPA Total
        tot_in_r = anchors.get('Total_进车')
        tot_out_r = anchors.get('Total_出车')
        tot_in = int(clean_num(ws.cell(tot_in_r, c_day).value)) if tot_in_r else 0
        tot_out = int(clean_num(ws.cell(tot_out_r, c_day).value)) if tot_out_r else 0
        
        # CPA3
        cpa3_in_r = anchors.get('CPA3_进车')
        cpa3_out_r = anchors.get('CPA3_出车')
        cpa3_in = int(clean_num(ws.cell(cpa3_in_r, c_day).value)) if cpa3_in_r else 0
        cpa3_out = int(clean_num(ws.cell(cpa3_out_r, c_day).value)) if cpa3_out_r else 0
        
        # MEB (P3 修复：具名 L5出车 优先于无标签行)
        meb_in = 0
        meb_out = 0
        if meb_block:
            for offset in [1, 0]:
                val = clean_num(ws.cell(meb_block + offset, c_day).value)
                if val > 0:
                    meb_in = int(val)
                    break
            val_out3 = clean_num(ws.cell(meb_block + 3, c_day).value)
            if val_out3 > 0:
                meb_out = int(val_out3)
            else:
                c2_m2 = str(ws.cell(meb_block + 2, 2).value or '')
                if '出车' in c2_m2:
                    val_out2 = clean_num(ws.cell(meb_block + 2, c_day).value)
                    if val_out2 > 0:
                        meb_out = int(val_out2)
                elif clean_num(ws.cell(meb_block + 4, c_day).value) > 0:
                    meb_out = int(clean_num(ws.cell(meb_block + 4, c_day).value))
                    
        # CPA2 (P1 修复：KW01-14 为块行直取，KW15-46 为块+2行的Total)
        cpa2_in = 0
        cpa2_out = 0
        if cpa2_block and cpa2_l1 and cpa2_l5:
            if cpa2_l5 == cpa2_l1 + 1:
                cpa2_in = int(clean_num(ws.cell(cpa2_l1, c_day).value))
                cpa2_out = int(clean_num(ws.cell(cpa2_l5, c_day).value))
            else:
                cpa2_in = int(clean_num(ws.cell(cpa2_l1 + 2, c_day).value))
                cpa2_out = int(clean_num(ws.cell(cpa2_l5 + 2, c_day).value))

        sum_in = cpa3_in + meb_in + cpa2_in
        sum_out = cpa3_out + meb_out + cpa2_out
        
        # P2 修复：多版本整条覆盖时，若新版本备注未包含当天，保留原有覆盖当天的备注
        final_remark = rem_text
        if d_str in records:
            old_rem = records[d_str]['remark']
            new_has_day = remark_covers_weekday(rem_text, wday_str)
            old_has_day = remark_covers_weekday(old_rem, wday_str)
            if not new_has_day and old_has_day:
                final_remark = old_rem

        records[d_str] = {
            'date': d_str,
            'weekday': wday_str,
            'source_sheet': sheet_name,
            'general_day_h': gen_day_h,
            'general_mid_h': gen_mid_h,
            'general_total_h': round(gen_day_h + gen_mid_h, 1),
            'general_raw': raw_status,
            'zy_day': zy_day,
            'zy_mid': zy_mid,
            'prod_shift': prod_shift,
            'prod_shift_mid': prod_shift_mid,
            'meb_day_h': meb_day_h,
            'meb_mid_h': meb_mid_h,
            'mix_day_h': mix_day_h,
            'mix_mid_h': mix_mid_h,
            'pp_in_day_h': pp_in_day_h,
            'pp_in_mid_h': pp_in_mid_h,
            'pp_out_day_h': pp_out_day_h,
            'pp_out_mid_h': pp_out_mid_h,
            'cpa3_in': cpa3_in,
            'cpa3_out': cpa3_out,
            'meb_in': meb_in,
            'meb_out': meb_out,
            'cpa2_in': cpa2_in,
            'cpa2_out': cpa2_out,
            'total_in': tot_in,
            'total_out': tot_out,
            'sum_in': sum_in,
            'sum_out': sum_out,
            'remark': final_remark
        }
        
    sheet_audit.append({
        'sheet': sheet_name,
        'count': len(sheet_extracted_dates),
        'min': sheet_extracted_dates[0] if sheet_extracted_dates else '',
        'max': sheet_extracted_dates[-1] if sheet_extracted_dates else ''
    })

print(f"Extraction complete! Total unique dates: {len(records)}")

# ----------------- plan_inbox 补排 / 现行修订（2026-12-04 用户拍板：根据 plan_inbox 更新数据） -----------------
# 两层机制：
#   1) 现行修订周（PLAN_INBOX_PRIORITY_FILES）：用户以截图批确认 plan_inbox 为最新的周——
#      作息 + 进出车均跟随 plan_inbox，覆盖源簿旧值（仅记录有差异的行，值相同不动）。
#      维护约定：用户确认某周 plan_inbox 为最新时把该文件加入本集合；源簿追上后可移除。
#   2) 一般作息补排（非现行修订周）：只补源簿作息空白且 plan_inbox 有工时的日期；
#      源簿已有值一律不覆盖，进出车不动。
#   - 排除 _sample 示例文件（假数据，不得污染真实空白日）
import csv as _csv

PLAN_INBOX_DIR = 'plan_inbox'
PLAN_INBOX_CSV_RE = re.compile(r'^week_plan_\d{4}KW\d{2}.*\.csv$', re.IGNORECASE)
PLAN_INBOX_PRIORITY_FILES = {
    'week_plan_2026KW47.csv',   # 2026-12-04 截图批：11-18/19/20 进出车修订（取代 11-17 版旧值）
    'week_plan_2026KW48.csv',   # 2026-12-04 截图批：11-28 进 470→495、11-29 出 215→275；11-23~29 作息源簿未排
    'week_plan_2026KW49.csv',   # 2026-12-04 11:08 截图批（最新版，12-02 日班 10h）：11-30 源簿为旧值（进 430/出 285、作息未排）→ 695/270、8+11
    'week_plan_2026KW50.csv',   # 2026-12-04 16:15 截图批：12-07~13 全部不在源簿范围内（源簿止于 11-30），仅入线上系统
}

def _pi_hours(val):
    """8/10/11 → float；休/0/PF/停产/空/非法 → 0.0（与 plan_loader._parse_hours 同口径的宽松版）。"""
    s = str(val or '').strip()
    if s in ('', '0', '休', 'PF', '停产'):
        return 0.0
    try:
        f = float(s)
    except ValueError:
        return 0.0
    return f

def _pi_raw_token(val):
    """原始值显示：休/0 → PF（源簿词汇，保持分班次表「停产/PF」状态判定一致）。"""
    s = str(val or '').strip()
    if s in ('', '0', '休'):
        return 'PF' if s else ''
    return s

def _pi_int(val):
    """进出车台数：空/0 → 0；整数 → int；非整数/非法 → None（该日拒覆盖，防假 0 污染源簿值）。"""
    s = str(val or '').strip()
    if s in ('', '0'):
        return 0
    try:
        f = float(s)
        if f.is_integer() and f >= 0:
            return int(f)
    except ValueError:
        pass
    return None

supplement_log = []
priority_log = []
skipped_rest = []
out_of_range = []
if os.path.isdir(PLAN_INBOX_DIR):
    merged_pi = {}   # date_str -> (dict_row, file_name)
    for fname in sorted(os.listdir(PLAN_INBOX_DIR)):
        if not PLAN_INBOX_CSV_RE.match(fname) or '_sample' in fname.lower():
            continue
        with open(os.path.join(PLAN_INBOX_DIR, fname), encoding='utf-8-sig') as f:
            for row in _csv.DictReader(f):
                d = (row.get('日期') or '').strip()
                if not re.match(r'^\d{4}-\d{2}-\d{2}$', d):
                    continue
                if d in merged_pi:
                    old_row, old_name = merged_pi[d]
                    old_vals = (str(old_row.get('日班工时')), str(old_row.get('中班工时')),
                                str(old_row.get('出车计划')), str(old_row.get('进车计划')))
                    new_vals = (str(row.get('日班工时')), str(row.get('中班工时')),
                                str(row.get('出车计划')), str(row.get('进车计划')))
                    if old_vals != new_vals:
                        print(f"[WARN] plan_inbox 跨文件冲突 {d}: {old_name} vs {fname}——取 {fname}（字典序后者）")
                merged_pi[d] = (row, fname)
    for d, (row, fname) in sorted(merged_pi.items()):
        rec = records.get(d)
        if rec is None:
            if fname in PLAN_INBOX_PRIORITY_FILES:
                out_of_range.append(f"{d}（{fname}）")
            continue
        dh = _pi_hours(row.get('日班工时'))
        mh = _pi_hours(row.get('中班工时'))
        if fname in PLAN_INBOX_PRIORITY_FILES:
            # 现行修订周：作息 + 进出车均跟随 plan_inbox
            pi_out, pi_in = _pi_int(row.get('出车计划')), _pi_int(row.get('进车计划'))
            if pi_out is None or pi_in is None:
                print(f"[WARN] plan_inbox 进出车不可解析 {d}（{fname}）——该日跳过覆盖")
                continue
            changed = []
            if (rec['general_day_h'], rec['general_mid_h']) != (dh, mh):
                old_raw = rec['general_raw']
                rec['general_day_h'], rec['general_mid_h'] = dh, mh
                rec['general_total_h'] = round(dh + mh, 1)
                rec['general_raw'] = f"{_pi_raw_token(row.get('日班工时'))} / {_pi_raw_token(row.get('中班工时'))}"
                changed.append(f"作息 {old_raw}→{rec['general_raw']}")
            if (rec['total_out'], rec['total_in']) != (pi_out, pi_in):
                changed.append(f"出车 {rec['total_out']}→{pi_out}、进车 {rec['total_in']}→{pi_in}")
                rec['total_out'], rec['total_in'] = pi_out, pi_in
            if changed:
                rec['remark'] = (rec['remark'] + '；' if rec['remark'] else '') + \
                    f"plan_inbox 现行修订（{fname}，2026-12-04 截图批）：" + '，'.join(changed)
                priority_log.append(f"{d}: {'，'.join(changed)} ← {fname}")
        else:
            # 一般作息补排：只填源簿空白日，不覆盖已有值，不动进出车
            raw_norm = rec['general_raw'].replace(' ', '').replace('/', '')
            if raw_norm != '':
                continue                      # 源簿已排 → 不覆盖
            if dh == 0.0 and mh == 0.0:
                skipped_rest.append(f"{d}（plan_inbox 整日休，源簿亦空白，保留空白）")
                continue
            rec['general_day_h'] = dh
            rec['general_mid_h'] = mh
            rec['general_total_h'] = round(dh + mh, 1)
            rec['general_raw'] = f"{_pi_raw_token(row.get('日班工时'))} / {_pi_raw_token(row.get('中班工时'))}"
            rec['remark'] = (rec['remark'] + '；' if rec['remark'] else '') + f"作息补自 plan_inbox/{fname}（源簿未排）"
            supplement_log.append(f"{d}: {rec['general_raw']} ← {fname}")

print(f"plan_inbox 现行修订（最新窗）: {len(priority_log)} 天")
for line in priority_log:
    print(f"  {line}")
if out_of_range:
    print(f"[info] plan_inbox 有 {len(out_of_range)} 天不在宽表日期范围内（源簿未排到），未纳入宽表（线上系统仍按 plan_inbox 加载）:")
    for line in out_of_range:
        print(f"  {line}")
print(f"plan_inbox 作息补排: {len(supplement_log)} 天")
for line in supplement_log:
    print(f"  {line}")
for line in skipped_rest:
    print(f"  [跳过] {line}")

# ----------------- Build Target Excel Workbook -----------------
wb_out = openpyxl.Workbook()
wb_out.remove(wb_out.active)

# Styling Definitions
font_title = Font(name='微软雅黑', size=14, bold=True, color='1F4E78')
font_header = Font(name='微软雅黑', size=10, bold=True, color='FFFFFF')
font_body = Font(name='微软雅黑', size=10, color='000000')
font_bold = Font(name='微软雅黑', size=10, bold=True, color='000000')
font_meta = Font(name='微软雅黑', size=9, color='595959')

fill_header_main = PatternFill(start_color='1F4E78', end_color='1F4E78', fill_type='solid') # Deep Navy
fill_header_hours = PatternFill(start_color='2F5597', end_color='2F5597', fill_type='solid') # Slate Blue
fill_header_prod = PatternFill(start_color='1E7145', end_color='1E7145', fill_type='solid') # Dark Green
fill_header_audit = PatternFill(start_color='7030A0', end_color='7030A0', fill_type='solid') # Purple

fill_zebra_light = PatternFill(start_color='F2F5F9', end_color='F2F5F9', fill_type='solid') # Soft blue-gray
fill_weekend = PatternFill(start_color='FFF2CC', end_color='FFF2CC', fill_type='solid') # Soft Yellow

border_thin = Border(
    left=Side(style='thin', color='D9D9D9'),
    right=Side(style='thin', color='D9D9D9'),
    top=Side(style='thin', color='D9D9D9'),
    bottom=Side(style='thin', color='D9D9D9')
)

align_center = Alignment(horizontal='center', vertical='center')
align_right = Alignment(horizontal='right', vertical='center')
align_left = Alignment(horizontal='left', vertical='center', wrap_text=True)

# ----------------- Sheet 1: 每日计划宽表 -----------------
ws1 = wb_out.create_sheet('每日计划宽表')
ws1.views.sheetView[0].showGridLines = True

headers_s1 = [
    ('日期', 13, align_center, fill_header_main),
    ('星期', 9, align_center, fill_header_main),
    ('来源周次', 11, align_center, fill_header_main),
    ('综合作息_日班h', 14, align_right, fill_header_hours),
    ('综合作息_中班h', 14, align_right, fill_header_hours),
    ('综合作息_合计h', 14, align_right, fill_header_hours),
    ('综合作息_原始值(日/中)', 18, align_center, fill_header_hours),
    ('综合班次(日/中)', 13, align_center, fill_header_hours),
    ('生产班次_班组(A/B)', 14, align_center, fill_header_hours),
    ('MEB专线_日班h', 14, align_right, fill_header_hours),
    ('MEB专线_中班h', 14, align_right, fill_header_hours),
    ('Mix混线_日班h', 14, align_right, fill_header_hours),
    ('Mix混线_中班h', 14, align_right, fill_header_hours),
    ('PP上线口_日班h', 14, align_right, fill_header_hours),
    ('PP上线口_中班h', 14, align_right, fill_header_hours),
    ('PP下线口_日班h', 14, align_right, fill_header_hours),
    ('PP下线口_中班h', 14, align_right, fill_header_hours),
    ('CPA3_进车', 12, align_right, fill_header_prod),
    ('CPA3_出车', 12, align_right, fill_header_prod),
    ('MEB_进车', 12, align_right, fill_header_prod),
    ('MEB_出车', 12, align_right, fill_header_prod),
    ('CPA2_进车', 12, align_right, fill_header_prod),
    ('CPA2_出车', 12, align_right, fill_header_prod),
    ('Total_进车', 12, align_right, fill_header_prod),
    ('Total_出车', 12, align_right, fill_header_prod),
    ('进车对账', 14, align_center, fill_header_audit),
    ('出车对账', 14, align_center, fill_header_audit),
    ('生产与开班模式备注 (Remark)', 50, align_left, fill_header_main)
]

for col_idx, (col_name, col_w, col_align, col_fill) in enumerate(headers_s1, 1):
    cell = ws1.cell(1, col_idx, col_name)
    cell.font = font_header
    cell.fill = col_fill
    cell.alignment = align_center
    cell.border = border_thin
    ws1.column_dimensions[get_column_letter(col_idx)].width = col_w

row_idx = 2
for d_str in sorted(records.keys()):
    r = records[d_str]
    is_weekend = r['weekday'] in ['星期六', '星期日']
    row_fill = fill_weekend if is_weekend else (fill_zebra_light if row_idx % 2 == 1 else None)
    
    # P4 修复：取消 total==0 强制标 OK，真实显示缺口
    if r['total_in'] == r['sum_in']:
        in_chk = 'OK'
    elif r['total_in'] == 0 and r['sum_in'] > 0:
        in_chk = f"缺总计({r['sum_in']:+d})"
    else:
        in_chk = f"{r['total_in'] - r['sum_in']:+d}"
        
    if r['total_out'] == r['sum_out']:
        out_chk = 'OK'
    elif r['total_out'] == 0 and r['sum_out'] > 0:
        out_chk = f"缺总计({r['sum_out']:+d})"
    else:
        out_chk = f"{r['total_out'] - r['sum_out']:+d}"
    
    row_data = [
        r['date'],
        r['weekday'],
        r['source_sheet'],
        r['general_day_h'],
        r['general_mid_h'],
        r['general_total_h'],
        r['general_raw'],
        f"{r['zy_day']}/{r['zy_mid']}",
        r['prod_shift'],
        r['meb_day_h'],
        r['meb_mid_h'],
        r['mix_day_h'],
        r['mix_mid_h'],
        r['pp_in_day_h'],
        r['pp_in_mid_h'],
        r['pp_out_day_h'],
        r['pp_out_mid_h'],
        r['cpa3_in'],
        r['cpa3_out'],
        r['meb_in'],
        r['meb_out'],
        r['cpa2_in'],
        r['cpa2_out'],
        r['total_in'],
        r['total_out'],
        in_chk,
        out_chk,
        r['remark']
    ]
    
    for c_idx, val in enumerate(row_data, 1):
        cell = ws1.cell(row_idx, c_idx, val)
        cell.font = font_body
        cell.border = border_thin
        if row_fill:
            cell.fill = row_fill
        cell.alignment = headers_s1[c_idx - 1][2]
        
        # Number formats
        if c_idx in [4, 5, 6, 10, 11, 12, 13, 14, 15, 16, 17]:
            cell.number_format = '0.0'
        elif c_idx in [18, 19, 20, 21, 22, 23, 24, 25]:
            cell.number_format = '#,##0'

    row_idx += 1

ws1.freeze_panes = 'C2'


# ----------------- Sheet 2: 分班次作息计划 -----------------
ws2 = wb_out.create_sheet('分班次作息计划')
ws2.views.sheetView[0].showGridLines = True

headers_s2 = [
    ('日期', 13, align_center, fill_header_main),
    ('班次', 8, align_center, fill_header_main),
    ('星期', 9, align_center, fill_header_main),
    ('来源周次', 11, align_center, fill_header_main),
    ('生产班次_班组(A/B)', 13, align_center, fill_header_main),
    ('综合作息h', 12, align_right, fill_header_hours),
    ('MEB专线h', 12, align_right, fill_header_hours),
    ('Mix混线h', 12, align_right, fill_header_hours),
    ('PP上线口h', 12, align_right, fill_header_hours),
    ('PP下线口h', 12, align_right, fill_header_hours),
    ('日计划进车(台)', 14, align_right, fill_header_prod),
    ('日计划出车(台)', 14, align_right, fill_header_prod),
    ('班次状态/备注', 45, align_left, fill_header_main)
]

for col_idx, (col_name, col_w, col_align, col_fill) in enumerate(headers_s2, 1):
    cell = ws2.cell(1, col_idx, col_name)
    cell.font = font_header
    cell.fill = col_fill
    cell.alignment = align_center
    cell.border = border_thin
    ws2.column_dimensions[get_column_letter(col_idx)].width = col_w

row_idx = 2
for d_str in sorted(records.keys()):
    r = records[d_str]
    is_weekend = r['weekday'] in ['星期六', '星期日']
    
    # Day Shift
    row_fill_day = fill_weekend if is_weekend else (fill_zebra_light if row_idx % 4 in [0, 1] else None)
    day_status = '正常生产' if r['general_day_h'] > 0 else ('停产/PF' if 'PF' in r['general_raw'] else '无作息')
    day_data = [
        r['date'],
        r['zy_day'] or '日班',
        r['weekday'],
        r['source_sheet'],
        r['prod_shift'],
        r['general_day_h'],
        r['meb_day_h'],
        r['mix_day_h'],
        r['pp_in_day_h'],
        r['pp_out_day_h'],
        r['total_in'],
        r['total_out'],
        f"[{day_status}] " + r['remark'][:60] if r['remark'] else day_status
    ]
    for c_idx, val in enumerate(day_data, 1):
        cell = ws2.cell(row_idx, c_idx, val)
        cell.font = font_body
        cell.border = border_thin
        if row_fill_day:
            cell.fill = row_fill_day
        cell.alignment = headers_s2[c_idx - 1][2]
        if c_idx in [6, 7, 8, 9, 10]:
            cell.number_format = '0.0'
        elif c_idx in [11, 12]:
            cell.number_format = '#,##0'
    row_idx += 1
    
    # Mid Shift
    mid_status = '正常生产' if r['general_mid_h'] > 0 else ('停产/PF' if 'PF' in r['general_raw'] else '无作息')
    mid_data = [
        r['date'],
        r['zy_mid'] or '中班',
        r['weekday'],
        r['source_sheet'],
        r['prod_shift_mid'],
        r['general_mid_h'],
        r['meb_mid_h'],
        r['mix_mid_h'],
        r['pp_in_mid_h'],
        r['pp_out_mid_h'],
        '',
        '',
        f"[{mid_status}]"
    ]
    for c_idx, val in enumerate(mid_data, 1):
        cell = ws2.cell(row_idx, c_idx, val)
        cell.font = font_body
        cell.border = border_thin
        if row_fill_day:
            cell.fill = row_fill_day
        cell.alignment = headers_s2[c_idx - 1][2]
        if c_idx in [6, 7, 8, 9, 10]:
            cell.number_format = '0.0'
    row_idx += 1

ws2.freeze_panes = 'C2'


# ----------------- Sheet 3: 元数据与处理日志 -----------------
ws3 = wb_out.create_sheet('元数据与处理日志')
ws3.views.sheetView[0].showGridLines = True

ws3.cell(1, 1, '涂装车间生产计划提取日志与元数据 (Metadata)').font = font_title
ws3.cell(3, 1, '源文件路径:').font = font_bold
ws3.cell(3, 2, source_path).font = font_body
ws3.cell(4, 1, '生成时间:').font = font_bold
ws3.cell(4, 2, datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')).font = font_body
ws3.cell(5, 1, '处理工作表数:').font = font_bold
ws3.cell(5, 2, f"{len(kw_sheets)} 个 ({kw_sheets[0]} ~ {kw_sheets[-1]})").font = font_body
ws3.cell(6, 1, '提取总日历天数:').font = font_bold
ws3.cell(6, 2, f"{len(records)} 天 ({sorted(records.keys())[0]} 至 {sorted(records.keys())[-1]})").font = font_body

# P6 披露：日历空洞说明
ws3.cell(7, 1, '缺失周说明 (停产未排周):').font = font_bold
ws3.cell(7, 2, '2025-12-22 ~ 2025-12-28 (圣诞停产周，源簿未建表); 2026-02-16 ~ 2026-02-22 (春节停产周，源簿未建表)').font = font_body

# plan_inbox 补排/现行修订披露（2026-12-04）：最新窗作息+进出车跟随 plan_inbox；其余空白日只补作息
ws3.cell(8, 1, 'plan_inbox 补排/现行修订:').font = font_bold
_meta_parts = []
if priority_log:
    _meta_parts.append('现行修订(最新窗) ' + '; '.join(priority_log))
if supplement_log:
    _meta_parts.append('作息补排 ' + '; '.join(supplement_log))
if skipped_rest:
    _meta_parts.append('跳过 ' + '; '.join(skipped_rest))
ws3.cell(8, 2, '; '.join(_meta_parts) if _meta_parts else '无').font = font_body

headers_s3 = [('工作表名称', 16), ('提取天数', 12), ('起始日期', 14), ('截止日期', 14)]
for c_idx, (h_name, h_w) in enumerate(headers_s3, 1):
    cell = ws3.cell(9, c_idx, h_name)
    cell.font = font_header
    cell.fill = fill_header_main
    cell.alignment = align_center
    cell.border = border_thin
    ws3.column_dimensions[get_column_letter(c_idx)].width = h_w

for r_idx, audit_row in enumerate(sheet_audit, 10):
    ws3.cell(r_idx, 1, audit_row['sheet']).alignment = align_center
    ws3.cell(r_idx, 2, audit_row['count']).alignment = align_right
    ws3.cell(r_idx, 3, audit_row['min']).alignment = align_center
    ws3.cell(r_idx, 4, audit_row['max']).alignment = align_center
    for c_idx in range(1, 5):
        cell = ws3.cell(r_idx, c_idx)
        cell.font = font_body
        cell.border = border_thin
        if r_idx % 2 == 1:
            cell.fill = fill_zebra_light

ws3.column_dimensions['A'].width = 18
ws3.column_dimensions['B'].width = 14
ws3.column_dimensions['C'].width = 16
ws3.column_dimensions['D'].width = 16

# Save workbook
wb_out.save(output_file)
print(f"Saved: {output_file}")

# Copy to Desktop
try:
    shutil.copy2(output_file, desktop_copy)
    print(f"Copied to Desktop: {desktop_copy}")
except Exception as e:
    print(f"Failed to copy to desktop: {e}")
