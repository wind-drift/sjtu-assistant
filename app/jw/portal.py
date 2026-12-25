"""Allowlisted read-only views of the SJTU teaching portal. No arbitrary URLs or JS from MCP."""

import json
import re
import time
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit

from auth import (
    HOME,
    HOST,
    ROOT,
    SESSION,
    SITE,
    BrowserError,
    Problem,
    sync_playwright,
    vault,
)

LINKS = json.loads((ROOT / "links.json").read_text(encoding="utf-8"))
READS = frozenset((ROOT / "reads.txt").read_text(encoding="utf-8").splitlines())
EXTERNAL = "重修额度查询【学生】"
SCHEDULE = "个人课表查询"
WEEKLY = "学生课表查询（按周次）"
GRADES = "学生成绩明细查询"
GPA = "GPA/学积分查询"
PERSON = "查询个人信息"
PLAN = "个人培养方案"
TABS = {
    PERSON: [
        "基本信息",
        "学籍信息",
        "其他信息",
        "联系方式",
        "家庭成员",
        "奖惩信息",
        "学籍异动",
        "学习简历",
        "学年鉴定",
    ],
    PLAN: ["修读要求", "课程信息", "变更申请记录"],
}
FIELDS = {
    PLAN: "",
    SCHEDULE: "xnm xqm",
    PERSON: "",
    "课程对照表": "jg_id kcglbm_id kch_cx tybj_cx",
    "培养计划课程查询": "xnm_cx xqm_cx njdm_id_cx kkbm_id_cx kkxy_id_cx jg_id_cx zyh_id_cx ksxsdm_cx xdlx kkzt_cx kclbdm_cx kcxzdm_cx kch_cx",
    "选课名单查询": "xnm xqm kkxy_id kclbdm kcxzmc kklxdm kcgsdm xdbj fxbj cxbj zxbj kkzt xklc kch jxbmc jsxx sfytb",
    "学生成绩查询": "xnm xqm kcbjdm_cx",
    GRADES: "xnm xqm",
    GPA: "qsXnxq zzXnxq cjcx",
    "考试信息查询": "cx_xnm cx_xqm cx_ksmcdmb_id cx_ksrq kkbm_id cx_kch kc_cx",
    "专业培养计划查询": "dl nj_cx jg_id zyh_id_cx",
    "教学进度查询导出": "xnm xqm xqh_id kkbm_id njdm_id zyh_id kch bjmc jxbmc kcxzdm xsdm jsxm zc rlzt kcmc cdmc",
    "上课课程查询": "xnm xqm kkbm_id kcdm sftsk nj jxbmc",
    "学生修业情况查询": "",
    "学生辅修学业情况查询": "",
    WEEKLY: "xnm xqm zs",
}
AUTO = {PERSON, PLAN, "学生修业情况查询", "学生辅修学业情况查询"}
assert set(FIELDS) == set(LINKS) - {EXTERNAL}


def source(topic):
    ident, path = LINKS[topic]
    return SITE + path + "?gnmkdm=" + ident + "&layout=default"


def allowed(method, url, topic):
    u = urlsplit(url)
    if (
        u.scheme != "https"
        or u.netloc != HOST
        or "%" in u.path
        or ".." in u.path
        or "\\" in u.path
    ):
        return False
    if method == "GET":
        if re.fullmatch(
            r"/[a-zA-Z0-9_./@+-]+\.(js|css|png|gif|ico|jpe?g|woff2?|ttf|svg)",
            u.path,
            re.IGNORECASE,
        ):
            return True
        if topic is None:
            return url == HOME
        if url == source(topic):
            return True
    if topic is None or method not in ("GET", "POST") or u.path not in READS:
        return False
    ids = parse_qs(u.query).get("gnmkdm", [])
    return (
        not ids
        or ids == [LINKS[topic][0]]
        or (
            topic == SCHEDULE
            and u.path == "/jssygl/sykbcx_cxKfxSykbcxIndex.html"
            and ids == ["N704551"]
        )
        or (
            topic == GPA
            and u.path == "/cjgl/common_cxGnzdxxList.html"
            and ids == ["N309130"]
        )
    )


def auth_error():
    return Problem("auth_required", "请在本机上运行 login jw，用 jAccount 扫码后重试。")


def status():
    import httpx

    raw = vault(SESSION)
    if not raw:
        raise auth_error()
    cookies = {i["name"]: i["value"] for i in json.loads(raw)}
    try:
        r = httpx.get(
            HOME, cookies=cookies, follow_redirects=False, timeout=12, trust_env=False
        )
    except httpx.HTTPError:
        raise Problem("network", "无法连接交大教务网。") from None
    if r.is_redirect or r.status_code in (401, 403) or "jaccountlogin" in r.text:
        raise auth_error()
    if r.status_code != 200:
        raise Problem("network", "教务网当前不可用。")
    found = [
        k for k, (ident, path) in LINKS.items() if ident in r.text and path in r.text
    ]
    if not found:
        raise Problem("menu", "教务菜单无法识别，请检查登录状态。")
    return {
        "authorized": True,
        "queries": [k for k in found if k != EXTERNAL],
        "source": HOME,
        "external_links_only": {
            EXTERNAL: "https://mentor.sjtu.edu.cn/jwc/retake-quota/"
        }
        if EXTERNAL in found
        else {},
    }


@contextmanager
def open_view(topic):
    if topic not in FIELDS:
        raise Problem("unsupported", "请从 jw_catalog 返回的查询名称中选择。")
    raw = vault(SESSION)
    if not raw:
        raise auth_error()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, channel="chromium")
        try:
            ctx = browser.new_context(
                locale="zh-CN",
                accept_downloads=False,
                service_workers="block",
                viewport={"width": 1600, "height": 1000},
            )
            ctx.add_cookies(json.loads(raw))
            t = ctx.new_page()
            t.set_default_timeout(14000)
            pending = set()
            failed = set()

            def route(r):
                req = r.request
                if allowed(req.method, req.url, topic):
                    if req.resource_type in ("xhr", "fetch"):
                        pending.add(req)
                    r.continue_()
                else:
                    if req.resource_type in ("xhr", "fetch", "document"):
                        failed.add("blocked")
                    r.abort()

            def finish(req):
                if req in pending:
                    pending.discard(req)
                    if req.failure and "ABORTED" not in req.failure:
                        failed.add("failed")

            ctx.route("**/*", route)
            ctx.on("requestfinished", finish)
            ctx.on("requestfailed", finish)

            def response(r):
                if r.request in pending and (r.status >= 400 or r.status in [301, 302]):
                    failed.add("upstream")

            ctx.on("response", response)

            def settle():
                end = time.monotonic() + 20
                t.wait_for_timeout(380)
                while pending or t.evaluate(
                    "()=>Boolean(window.jQuery && window.jQuery.active)"
                ):
                    if time.monotonic() > end:
                        raise Problem(
                            "timeout",
                            "教务查询未完成，请缩小课程、周次等查询范围或稍后重试。",
                        )
                    t.wait_for_timeout(160)
                t.wait_for_timeout(150)
                if (
                    t.evaluate("()=>!!document.getElementById('authJwglxtLoginURL')")
                    or "登录" in t.title()
                ):
                    raise auth_error()

            try:
                resp = t.goto(source(topic), wait_until="domcontentloaded")
            except BrowserError:
                if "blocked" in failed:
                    raise auth_error() from None
                raise
            if not resp or resp.status in [401, 403]:
                raise auth_error()
            if resp.status >= 400:
                raise Problem("network", "查询页面不可用。")
            settle()
            if topic != PLAN and not t.title().strip():
                raise Problem("page", "教务页面未成功加载。")
            yield t, settle, failed
        finally:
            browser.close()


FIELDS_JS = """ids=>{
 let out={};
 for(let key of ids){
  const e=document.getElementById(key); if(!e)continue;
  const label=e.closest('.form-group')?.querySelector('label')?.textContent.trim()||e.placeholder||key;
  if(e.tagName==='SELECT'){
    let options=[];for(let o of e.options)options.push(o.textContent.trim());
    out[key]={label,selected:e.selectedOptions[0]?.textContent.trim()||'',options}
  } else out[key]={label,selected:e.value||''};
 }return out
}"""
SET_JS = """([key,index,value])=>{
 let e=document.getElementById(key);if(!e||e.disabled)return false;
 if(index===null){if(e.type!=='text')return false;e.value=value;e.dispatchEvent(new Event('input',{bubbles:true}));}
 else {e.selectedIndex=index;if(window.jQuery)window.jQuery(e).trigger('chosen:updated');}
 e.dispatchEvent(new Event('change',{bubbles:true}));return true
}"""


def fields(t, topic):
    return t.evaluate(FIELDS_JS, FIELDS[topic].split())


def apply(t, topic, key, value):
    f = fields(t, topic).get(key)
    if not f:
        raise Problem("field", f"当前页面无筛选项 {key}。")
    idx = None
    if "options" in f:
        matches = [
            i
            for i, v in enumerate(f["options"])
            if v == value or (key == "zs" and v.startswith(value + "("))
        ]
        if len(matches) != 1:
            raise Problem(
                "option", f"{key} 的选项无效或不唯一，请用 jw_options 查看可选文字。"
            )
        idx = matches[0]
    elif not re.fullmatch(r"[\w .,+()（）/、：·\-]{1,80}", value):
        raise Problem("input", "筛选文本只能使用课程、教师、班级等普通检索文字。")
    if not t.evaluate(SET_JS, [key, idx, value]):
        raise Problem("input", "筛选控件不可用。")


# Preserve day positions across merged cells and keep all simultaneous course entries.
TIMETABLE = r"""()=>{
 let tab=document.querySelector('table.timetable1,#myTab');
 if(!tab)return null;
 let width=tab.id==='myTab'?8:9,offset=width-7,grid=[],out=[],days=[];
 for(let i=0;i<tab.rows.length;i++){
   let row=tab.rows[i],x=0;grid[i]??=[];
   for(let c of row.cells){
     while(grid[i][x])x++;
     for(let dy=0;dy<c.rowSpan;dy++){
       grid[i+dy]??=[];
       for(let dx=0;dx<c.colSpan;dx++)grid[i+dy][x+dx]=true
     }
     let text=c.innerText.trim().replace(/\s*\n\s*/g,' ');
     if(i===width-8 && x>=offset)days.push(text);
     if(i>width-8 && x>=offset && text && c.colSpan===1)
        out.push({weekday:x-offset+1,day:days[x-offset],period:i-(width-8),length:c.rowSpan,details:text});
     x+=c.colSpan;
   }
 }
 return out
}"""
# Read visible header/cell pairs, including empty cells. Omit repeated identifiers.
TABLES = r"""()=>{
 const tables=[];
 for(const tab of document.querySelectorAll('table.ui-jqgrid-btable')){
   if(!tab.offsetWidth)continue;
   let columns=[],rows=[];
   for(let tr of tab.querySelectorAll('tr.jqgrow')){
     if(!tr.offsetWidth)continue;
     let row=[],labels=[];
     for(let c of tr.cells){
       if(!c.offsetWidth)continue;
       let id=c.getAttribute('aria-describedby'),label=document.getElementById(id)?.innerText.trim();
       if(!label||/^(学号|学生姓名|姓名|证件号码|身份证号|查看|操作)$/.test(label))continue;
       labels.push(label);
       row.push(c.innerText.trim().replace(/\s+/g,' ').replace(/\d{17}[\dXx]/g,'[已隐藏]'));
     }
     if(!row.length)continue;
     if(!columns.length)columns=labels;
     if(columns.length!==row.length)return [];
     rows.push(row)
   }
   if(rows.length)tables.push({columns,rows});
 }
 return tables
}"""
PAGE_INFO = r"""()=>{
 for(let pg of document.querySelectorAll('.ui-jqgrid-pager,.ui-jqgrid-toppager')){
   if(!pg.offsetWidth)continue;
   let input=pg.querySelector('.ui-pg-input'),desc=pg.querySelector('.ui-paging-info')?.innerText||'';
   let m=desc.replace(/,/g,'').match(/共\s*(\d+)\s*条/);
   if(input && m)return {page:Number(input.value),count:Number(m[1]),size:Number(pg.querySelector('select')?.value||15)};
 }
 return null
}"""
CHANGE_PAGE = """n=>{
 for(let e of document.querySelectorAll('.ui-pg-input')){
    if(!e.offsetWidth)continue;
    e.value=String(n);
    let event=window.jQuery.Event('keypress',{which:13,keyCode:13});
    window.jQuery(e).trigger(event);
    return true
 }return false
}"""
TEXT = r"""()=>{
 let txt=document.body.innerText;
 return txt.replace(/沪交ICP备[\s\S]*$/,'').replace(/[ \u00a0]*\t[ \u00a0]*(\t[ \u00a0]*)*/g,' | ')
           .replace(/(?:\s*\n\s*)+/g,'\n').trim()
}"""


def query(
    topic, filters=None, section=None, page=1, row=None, options=False, option_key=None
):
    if topic not in FIELDS:
        raise Problem("topic", "请选择目录中的只读查询。")
    filters = filters or {}
    keys = FIELDS[topic].split()
    if set(filters) - set(keys) or any(
        not isinstance(v, str) or len(v) > 100 for v in filters.values()
    ):
        raise Problem("filter", "请用 jw_options 核对筛选字段和值。")
    if section and section not in TABS.get(topic, []):
        raise Problem("section", "此分栏未开放。")
    if row and topic != GRADES:
        raise Problem("row", "仅成绩明细可按本页课程序号展开。")
    if option_key and option_key not in keys:
        raise Problem("field", "筛选项不存在。")
    with open_view(topic) as (t, settle, failed):
        result = {"topic": topic, "source": source(topic)}
        if topic == PLAN and "没有个人培养方案" in t.evaluate(TEXT):
            if options:
                return dict(
                    result, fields={}, sections=[], notice="网站提示没有个人培养方案。"
                )
            return dict(
                result,
                text="网站提示没有个人培养方案。可用专业培养计划查询、学生修业情况查询交叉核对。",
            )
        if section:
            if not t.evaluate(
                """label=>{for(let a of document.querySelectorAll('a'))if(a.offsetWidth&&a.innerText.trim()===label){a.click();return true}return false}""",
                section,
            ):
                raise Problem("section", "当前页面没有显示此分栏。")
            settle()
            result["section"] = section
        for key in keys:
            if key not in filters or key == "zs":
                continue
            apply(t, topic, key, filters[key])
            if key in {
                "xnm",
                "cx_xnm",
                "xnm_cx",
                "jg_id",
                "jg_id_cx",
                "nj_cx",
                "njdm_id_cx",
            }:
                settle()
        if topic == WEEKLY and ("xnm" in filters or "xqm" in filters):
            t.evaluate("()=>document.getElementById('to-search').click()")
            settle()
        if "zs" in filters:
            apply(t, topic, "zs", filters["zs"])
            settle()
        if options:
            data = fields(t, topic)
            if option_key:
                if option_key not in data:
                    raise Problem("field", "该字段暂不可用。")
                data = {option_key: data[option_key]}
            for entry in data.values():
                if len(entry.get("options", [])) > 45 and not option_key:
                    entry["option_count"] = len(entry["options"])
                    entry["options"] = entry["options"][:8]
                    entry["more"] = "用 option_key 查看完整列表"
            return dict(result, fields=data, sections=TABS.get(topic, []))
        if topic not in AUTO and topic != WEEKLY and (topic != SCHEDULE or filters):
            label = "统计" if topic == GPA else "查询"
            clicked = t.evaluate(
                r"""text=>{for(let el of document.querySelectorAll('button'))
                if(el.offsetWidth&&!el.disabled&&el.innerText.replace(/\s/g,'')===text){el.click();return true}
                return false}""",
                label,
            )
            if not clicked:
                raise Problem("query", "本站暂未显示可用的查询按钮。")
            settle()
        result["selected"] = {k: v["selected"] for k, v in fields(t, topic).items()}
        for k, v in filters.items():
            actual = result["selected"].get(k, "")
            if actual != v and not (k == "zs" and actual.startswith(v + "(")):
                raise Problem("filter", "站点未保留指定的筛选条件。")
        pg = t.evaluate(PAGE_INFO)
        if page > 1:
            if not pg or (page - 1) * pg["size"] >= pg["count"]:
                raise Problem("page", "该页不存在或当前视图不支持翻页。")
            if not t.evaluate(CHANGE_PAGE, page):
                raise Problem("page", "当前视图无法翻页。")
            settle()
            pg = t.evaluate(PAGE_INFO)
            if not pg or pg["page"] != page:
                raise Problem("page", "未能确认目标页。")
        if pg:
            result.update(
                pagination=pg,
                next_page=page + 1 if page * pg["size"] < pg["count"] else None,
            )
        if row:
            if not t.evaluate(
                """n=>{let r=document.querySelectorAll('#kcGrid tr.jqgrow')[n-1];if(r){r.click();return true}return false}""",
                row,
            ):
                raise Problem("row", "本页无该行课程。")
            settle()
            result["detail_row"] = row
        if failed:
            if "upstream" in failed:
                status()
            if topic == WEEKLY:
                raise Problem("week", "校历或课表加载不完整，不能确认周次，请重试。")
            result["warning"] = (
                "部分请求被拦截或加载失败，结果可能不完整，不可据此判断无记录。"
            )
        if topic in (SCHEDULE, WEEKLY):
            lessons = t.evaluate(TIMETABLE)
            if lessons is not None:
                result["classes"] = lessons
                if lessons:
                    return result
        if topic not in AUTO and topic not in (SCHEDULE, WEEKLY):
            tables = t.evaluate(TABLES)
            if tables:
                result["tables"] = tables
                return result
        text = t.evaluate(TEXT)
        if not text:
            raise Problem("empty", "页面没有返回可读文本。")
        text = re.sub(r"(?<!\d)\d{17}[\dXx](?!\w)", "[证件号码已隐藏]", text)
        result.update(text=text[:15500], truncated=len(text) > 15500)
        return result
