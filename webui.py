"""单页 Web 控制台（与 MCP 同进程）。"""

PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>火车票助手</title>
<style>
:root{
  --ink:#26304d; --mut:#5d6987;
  --clay:#f8fbff; --white:#ffffff;
  --blue:#7cc4ff; --blue-d:#4c9fe6;
  --sho:8px 8px 18px rgba(140,155,200,.36);
  --shi:inset -3px -3px 8px rgba(158,170,210,.34), inset 3px 3px 8px rgba(255,255,255,.96);
}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;color:var(--ink);font:15px/1.6 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
  background:radial-gradient(circle at 12% 16%,#dff0ff 0,transparent 42%),radial-gradient(circle at 88% 10%,#efe3ff 0,transparent 40%),radial-gradient(circle at 72% 92%,#ffe6df 0,transparent 46%),#eef3ff fixed}
h1,h2,h3,.serif{font-family:"Arial Rounded MT Bold","Yuanti SC","YouYuan","PingFang SC",sans-serif;font-weight:700}
header.top{max-width:1420px;margin:16px auto 0;padding:14px 22px;display:flex;justify-content:space-between;align-items:center;
  background:var(--clay);border:3px solid #fff;border-radius:26px;box-shadow:var(--sho),var(--shi)}
.brand{display:flex;align-items:baseline;gap:10px;font-size:21px;letter-spacing:.06em}
.brand em{font-style:normal;font-weight:400;font-size:11px;color:var(--mut);letter-spacing:.18em}
#tokenState{font-size:12px;color:var(--mut)}
.wrap{max-width:1420px;margin:0 auto;padding:0 16px 70px}
.hidden{display:none}
input,select{font:inherit;color:var(--ink);background:#eaf1ff;border:2px solid #fff;border-radius:12px;padding:7px 11px;
  box-shadow:inset 2px 2px 6px rgba(158,170,210,.35),inset -2px -2px 6px rgba(255,255,255,.9)}
input:focus,select:focus{outline:3px solid var(--blue-d);outline-offset:2px}
input[type=checkbox]{width:18px;height:18px;accent-color:var(--blue-d);vertical-align:middle;box-shadow:none}
label{display:flex;flex-direction:column;gap:4px;font-size:11px;letter-spacing:.08em;color:var(--mut)}
label.check{flex-direction:row;align-items:center;gap:8px;font-size:13px;color:var(--ink);letter-spacing:0}
.row{display:flex;flex-wrap:wrap;gap:14px;align-items:flex-end;margin:14px 0}
.btn{font:inherit;font-size:13px;font-weight:600;color:var(--ink);background:var(--clay);border:3px solid #fff;border-radius:16px;padding:8px 18px;cursor:pointer;
  box-shadow:4px 4px 10px rgba(140,155,200,.35),inset -2px -2px 6px rgba(160,172,210,.3),inset 2px 2px 6px #fff;
  transition:transform .2s cubic-bezier(.34,1.56,.64,1),box-shadow .2s ease-out}
.btn:hover{transform:translateY(-2px)}
.btn:active{transform:translateY(1px) scale(.98);box-shadow:2px 2px 6px rgba(140,155,200,.35),inset 2px 2px 8px rgba(160,172,210,.45)}
.btn:focus-visible{outline:3px solid var(--blue-d);outline-offset:2px}
.btn.pri{background:linear-gradient(180deg,#a9dcff,#7cc4ff);color:#0d3554}
.btn.danger{background:linear-gradient(180deg,#ffd4cb,#ffb3a6);color:#7d2418}
.btn:disabled{opacity:.45;cursor:default;transform:none}
.link{background:none;border:0;padding:2px 6px;font:inherit;font-size:12px;font-weight:600;color:#2f6fae;cursor:pointer;border-radius:8px}
.link:hover{background:#e3f1ff}
.link:focus-visible{outline:3px solid var(--blue-d);outline-offset:1px}
.link.danger{color:#b23c2b}
nav.tabs{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0 6px}
nav.tabs button{font:inherit;font-size:14px;font-weight:600;color:var(--mut);background:rgba(255,255,255,.78);border:3px solid #fff;border-radius:18px;padding:8px 20px;cursor:pointer;
  box-shadow:4px 4px 10px rgba(140,155,200,.25),inset 2px 2px 6px #fff;transition:transform .2s cubic-bezier(.34,1.56,.64,1)}
nav.tabs button:hover{transform:translateY(-2px)}
nav.tabs button.on{color:#0d3554;background:linear-gradient(180deg,#a9dcff,#7cc4ff);box-shadow:6px 6px 12px rgba(90,140,200,.35),inset -2px -2px 6px rgba(70,130,190,.35),inset 3px 3px 8px rgba(255,255,255,.75)}
section{display:none}
section.on{display:block;margin:14px 0;padding:16px 20px 20px;background:var(--clay);border:3px solid #fff;border-radius:26px;box-shadow:var(--sho),var(--shi)}
.sec-head{display:flex;justify-content:space-between;align-items:baseline;margin:4px 0 12px}
.sec-head h2{margin:0;font-size:17px;letter-spacing:.08em}
.hint{color:var(--mut);font-size:12px;margin:8px 0}
.mut{color:var(--mut);font-size:12px}
.ok{color:#1f7a4d}.bad{color:#b23c2b}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(168px,1fr));gap:12px}
.tile{padding:14px 16px;border-radius:20px;border:3px solid #fff;background:var(--clay);
  box-shadow:5px 5px 12px rgba(140,155,200,.3),inset -2px -2px 6px rgba(160,172,210,.3),inset 2px 2px 6px #fff}
.tile:nth-child(1){background:#dcefff}.tile:nth-child(2){background:#e3dcff}
.tile:nth-child(3){background:#d6f5e3}.tile:nth-child(4){background:#ffeed0}
.tile .k{font-size:11px;letter-spacing:.14em;color:#55617e}
.tile .v{font-size:20px;margin:6px 0 2px;font-weight:700}
.tile .s{font-size:12px;color:#55617e}
details.raw{margin:14px 0}
details.raw summary{cursor:pointer;color:var(--mut);font-size:12px}
pre{background:#2b3350;color:#e6efff;padding:14px;border-radius:18px;overflow:auto;max-height:320px;font-size:12px;line-height:1.5}
.board{overflow-x:auto;padding-bottom:6px}
.thead,.trow{display:grid;grid-template-columns:24px 60px 112px 84px 112px 96px 92px;gap:10px;align-items:center;min-width:640px}
.thead{font-size:11px;letter-spacing:.14em;color:var(--mut);padding:4px 14px}
.trow{margin:8px 0;padding:10px 14px;background:#eef4ff;border:3px solid #fff;border-radius:18px;
  box-shadow:4px 4px 10px rgba(140,155,200,.28),inset -2px -2px 6px rgba(160,172,210,.25),inset 2px 2px 6px #fff}
.trow:nth-child(even){background:#e9f7f0}
.tcode{font-size:15px;font-weight:700;letter-spacing:.02em}
.ttime b{display:block;font-size:17px;font-variant-numeric:tabular-nums}
.ttime i{font-style:normal;font-size:12px;color:var(--mut)}
.tdur{font-size:12px;color:var(--mut)}
.tseat b{font-size:14px}
.tseat b.n{font-weight:400;color:var(--mut)}
.tseat em{font-style:normal;display:block;font-size:12px;color:var(--mut)}
.tseat i{font-style:normal;font-size:11px;color:#b23c2b;display:block}
.tops{text-align:right;white-space:nowrap}
.taskrow{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:center;min-width:0;margin:8px 0;padding:10px 14px;background:#f0f5ff;border:3px solid #fff;border-radius:18px;
  box-shadow:4px 4px 10px rgba(140,155,200,.28),inset -2px -2px 6px rgba(160,172,210,.25),inset 2px 2px 6px #fff}
.taskrow .tid{width:18px}
.taskrow .trip{flex:1 1 220px;min-width:170px}
.taskrow .tres{flex:1 1 150px}
.taskrow .tops{white-space:normal;margin-left:auto}
#taskList{overflow-x:auto}
.tid{color:var(--mut);font-size:12px}
.trip b{display:block;font-size:14px}
.trip i{font-style:normal;font-size:12px;color:var(--mut)}
.state{font-size:12px;text-align:center;border-radius:12px;padding:2px 0;border:2px solid #fff;background:#e7ecfb;color:#55658b}
.state.run{background:#c9f3da;color:#186b41}
.state.done{background:#cfe9ff;color:#1c5b8f}
.state.warn{background:#ffe9b5;color:#7a5200}
.chip{display:inline-flex;align-items:center;gap:2px;padding:3px 10px;margin:2px;border-radius:14px;background:#dcefff;border:2px solid #fff;box-shadow:2px 2px 6px rgba(140,155,200,.3);font-weight:700;font-size:13px}
.chip .link{font-size:14px}
.chipbtn{font:inherit;font-size:13px;font-weight:600;color:var(--ink);background:#eef4ff;border:3px solid #fff;border-radius:14px;padding:4px 12px;margin:2px;cursor:pointer;box-shadow:3px 3px 8px rgba(140,155,200,.28),inset 2px 2px 5px #fff}
.chipbtn.on{background:linear-gradient(180deg,#a9dcff,#7cc4ff);color:#0d3554}
.chipbtn .mut{font-weight:400}
.swapbtn{width:40px;height:40px;border-radius:50%;border:3px solid #fff;background:#e6f0ff;color:#2f6fae;font-size:18px;line-height:1;cursor:pointer;box-shadow:3px 3px 8px rgba(140,155,200,.3),inset 2px 2px 5px #fff;transition:transform .2s cubic-bezier(.34,1.56,.64,1)}
.swapbtn:hover{transform:rotate(180deg)}
.swapbtn:focus-visible{outline:3px solid var(--blue-d);outline-offset:2px}
.moncol{display:grid;grid-template-columns:minmax(200px,.85fr) minmax(0,2.2fr) minmax(240px,1.05fr);gap:14px;align-items:stretch}
@media (max-width:1100px){.moncol{grid-template-columns:1fr}}
.sidepanel{background:#f2f8ff;border:3px solid #fff;border-radius:18px;padding:10px 14px;box-shadow:var(--shi);display:flex;flex-direction:column}
.sidepanel h3{margin:2px 0 8px;font-size:12px;letter-spacing:.14em;color:var(--mut)}
.logbox{flex:1;min-height:120px;max-height:620px;overflow:auto;font-size:12px;line-height:1.6;color:#41506e}
.logline{border-bottom:1px dashed #cbd6ec;padding:3px 0;word-break:break-all}
.sidehead{display:flex;justify-content:space-between;align-items:center;margin:12px 0 4px}
#taskList .tcomp{display:flex;justify-content:space-between;align-items:center;gap:8px;margin:6px 0;padding:7px 10px;border-radius:14px;background:#fff;border:2px solid #e6eefc;box-shadow:2px 2px 6px rgba(140,155,200,.18);cursor:pointer}
#taskList .tcomp.on{border-color:#8cc9ff;background:#eaf5ff}
.tcomp .trt{font-weight:700;font-size:13px}
.tcomp .state{flex:0 0 auto}
.tcomp .tstate{display:flex;align-items:center;gap:8px;flex:0 0 auto}
.tsw{font:inherit;font-size:12px;font-weight:700;padding:3px 10px;border-radius:12px;border:2px solid #fff;background:#e6f0ff;color:#2f6fae;cursor:pointer;box-shadow:2px 2px 5px rgba(140,155,200,.25),inset 1px 1px 3px #fff}
.tsw:hover{background:#cfe4ff}
.tsw:focus-visible{outline:3px solid var(--blue-d);outline-offset:2px}
.seatdlg{margin:8px 0;padding:10px 14px;border-radius:18px;border:3px solid #fff;background:#f2f7ff;box-shadow:4px 4px 10px rgba(140,155,200,.25),inset 2px 2px 6px #fff;max-width:640px}
.sdhead{margin-bottom:6px}
.sdrow{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.sdaisle{margin:0 12px;color:var(--mut);font-size:12px}
.seatbtn{width:34px;height:34px;border-radius:10px;border:3px solid #fff;background:#e3ecff;color:#3a4a66;font-weight:700;cursor:pointer;box-shadow:2px 2px 6px rgba(140,155,200,.3),inset 1px 1px 4px #fff}
.seatbtn.on{background:linear-gradient(180deg,#a9dcff,#7cc4ff);color:#0d3554}
.seatbtn:focus-visible{outline:3px solid var(--blue-d);outline-offset:2px}
.bedcell{display:inline-flex;align-items:center;gap:6px;margin-right:14px}
.mini{width:26px;height:26px;border-radius:50%;border:2px solid #fff;background:#e3ecff;color:#3a4a66;font-weight:700;cursor:pointer;box-shadow:2px 2px 5px rgba(140,155,200,.3),inset 1px 1px 3px #fff}
.mini:hover{background:#cfe4ff}
.auto{font-size:12px}
.tres{font-size:12px}
.accline{margin:10px 0 2px;font-size:14px}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:8px;vertical-align:middle}
.dot.on{background:#48c78e}
.dot.off{background:#c6cfe0}
#qrBox img{display:block;width:220px;height:220px;background:#fff;padding:10px;border:3px solid #fff;border-radius:22px;box-shadow:var(--sho),var(--shi);margin:14px 0}
#qrBox p{font-size:12px;color:var(--mut);margin:0}
table.list{width:100%;border-collapse:separate;border-spacing:0 6px;font-size:13px;margin-top:8px}
.list th{font-size:11px;letter-spacing:.1em;color:var(--mut);font-weight:400;text-align:left;padding:2px 8px}
.list td{background:#eef4ff;padding:7px 8px;border-top:3px solid #fff;border-bottom:3px solid #fff}
.list tr td:first-child{border-left:3px solid #fff;border-radius:14px 0 0 14px}
.list tr td:last-child{border-right:3px solid #fff;border-radius:0 14px 14px 0}
table.kv{border-collapse:separate;border-spacing:0 6px;font-size:13px;margin:8px 0}
.kv td{background:#eef4ff;padding:6px 10px;border-top:3px solid #fff;border-bottom:3px solid #fff}
.kv td:first-child{color:var(--mut);width:110px;border-left:3px solid #fff;border-radius:14px 0 0 14px}
.kv td:last-child{border-right:3px solid #fff;border-radius:0 14px 14px 0}
@media (prefers-reduced-motion: reduce){*{transition:none!important;animation:none!important}}

</style>
</head>
<body>
<header class="top">
  <div class="brand">火车票助手<em>个人票务台</em></div>
  <div class="conn"><span id="tokenState">未连接</span></div>
</header>
<div class="wrap">
  <nav class="tabs" id="nav">
    <button data-tab="status" class="on">总览</button>
    <button data-tab="account">账号</button>
    <button data-tab="query">查票</button>
    <button data-tab="tasks">监控</button>
    <button data-tab="order">下单</button>
  </nav>
  <section id="tab-status" class="on">
    <div class="sec-head"><h2>总览</h2><button id="btnStatus" class="link">刷新</button></div>
    <div id="statusBox"></div>
    <div id="notifyPanel" class="hidden">
      <div class="sec-head" style="margin-top:12px"><h2 style="font-size:15px">通知渠道</h2></div>
      <div class="row">
        <label>钉钉 Webhook<input id="nbDing" size="56" placeholder="https://oapi.dingtalk.com/robot/send?access_token=..."></label>
      </div>
      <div class="row">
        <label>钉钉加签密钥<input id="nbDingSecret" size="36" placeholder="SEC开头，可选"></label>
      </div>
      <div class="row">
        <label>飞书 Webhook<input id="nbFeishu" size="56" placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..."></label>
      </div>
      <div class="row">
        <label>飞书加签密钥<input id="nbFeishuSecret" size="36" placeholder="可选"></label>
      </div>
      <div class="row">
        <button id="btnNotifySave" class="btn pri">保存</button>
        <button id="btnNotifyTestDing" class="btn">测试钉钉</button>
        <button id="btnNotifyTestFeishu" class="btn">测试飞书</button>
        <button id="btnNotifyClose" class="link">收起</button>
      </div>
      <div id="nbMsg" class="hint"></div>
      <div class="hint">地址在钉钉 / 飞书群机器人里添加后复制。抢到票（已下单）时推一条消息。</div>
    </div>
  </section>
  <section id="tab-account">
    <div class="sec-head"><h2>12306 账号</h2></div>
    <div id="accBox" class="accline"></div>
    <div class="row">
      <button id="btnQr" class="btn pri">获取登录二维码</button>
      <button id="btnAccStatus" class="btn">刷新状态</button>
      <button id="btnPassengers" class="btn">常用联系人</button>
      <button id="btnPending" class="btn">未完成订单</button>
      <button id="btnLogout" class="btn danger">解绑</button>
    </div>
    <div id="accStatus" class="hint"></div>
    <div id="qrBox"></div>
    <div id="passBox"></div>
  </section>
  <section id="tab-query">
    <div class="sec-head"><h2>查票</h2></div>
    <div class="row">
      <label>出发<input id="qOrigin" value="北京" size="6"></label>
      <button class="swapbtn" type="button" onclick="swapEnds('qOrigin','qDest')" aria-label="交换出发地和目的地" title="交换出发/到达">⇄</button>
      <label>到达<input id="qDest" value="上海" size="6"></label>
      <label>日期<input id="qDate" type="date"></label>
      <label>席别<select id="qSeat"></select></label>
      <button id="btnQuery" class="btn pri">查询</button>
    </div>
    <details class="raw">
      <summary>更多条件</summary>
      <div class="row">
        <label>出发起<input id="qStart" value="00:00" size="5"></label>
        <label>止<input id="qEnd" value="23:59" size="5"></label>
        <label>车次<input id="qTrain" size="5" placeholder="G1"></label>
        <label>最高价<input id="qMax" type="number" min="0" value="0" style="width:72px"></label>
        <label>排序<select id="qSort"><option value="available">有票优先</option><option value="price">低价</option><option value="departure">早发</option><option value="arrival">早到</option><option value="duration">耗时短</option></select></label>
        <label class="check"><input type="checkbox" id="qOnly"> 只看有票</label>
        <button id="btnSale" class="btn">查起售时间</button>
      </div>
    </details>
    <div id="qMsg" class="hint"></div>
    <div id="qResult"></div>
    <div id="qDetail"></div>
  </section>
  <section id="tab-tasks">
    <div class="moncol">
      <div class="sidepanel">
        <h3>日志</h3>
        <div id="logBox" class="logbox"></div>
      </div>
      <div class="monmain">
        <div class="sec-head"><h2>监控</h2></div>
        <div class="row">
          <label>出发<input id="tOrigin" value="北京" size="6"></label>
          <button class="swapbtn" type="button" onclick="swapEnds('tOrigin','tDest')" aria-label="交换出发地和目的地" title="交换出发/到达">⇄</button>
          <label>到达<input id="tDest" value="上海" size="6"></label>
          <label>日期<input id="tDate" type="date"></label>
          <label>起<input id="tStart" value="00:00" size="5"></label>
          <label>止<input id="tEnd" value="23:59" size="5"></label>
          <button id="btnPickSearch" class="btn">搜索车次</button>
        </div>
        <div id="pickMsg" class="hint"></div>
        <div id="pickResult"></div>
        <div class="row">
          <label>乘客<input id="tPass" size="12" placeholder="空=本人"></label>
          <label>最高价<input id="tMax" type="number" value="0" style="width:72px"></label>
          <label>定时开枪<input id="tFire" type="datetime-local"></label>
          <label class="check"><input type="checkbox" id="tAuto" checked> 自动抢票</label>
          <label class="check" title="所选席别无票时自动改买同车次其它有票席别（不挑座位）；全部无票则停任务并提示手动候补"><input type="checkbox" id="tFallback"> 没座随机出票/候补</label>
          <button id="btnAddTask" class="btn pri">创建抢票任务</button>
        </div>
        <div class="hint">① 搜索车次 → ② 右侧候选池勾选车次 → ③ 右侧选席别 → ④ 右侧选座/铺位 → ⑤ 设乘客、定时开枪 → 创建。抢到即“已下单”并自动停止。</div>
      </div>
      <div class="sidepanel">
        <h3>候选池</h3>
        <div id="poolBox" class="hint">（空 — 搜索后勾选车次加入）</div>
        <button id="btnPoolClear" class="link">清空</button>
        <div id="seatPick" class="hint"></div>
        <div id="posPick"></div>
        <div class="sidehead"><h3>抢票任务</h3><button id="btnTasks" class="link">刷新</button></div>
        <div id="taskMsg" class="hint"></div>
        <div id="taskList"></div>
        <div id="taskOps" class="hint"></div>
        <pre id="taskDetail" class="hidden"></pre>
      </div>
    </div>
  </section>
  <section id="tab-order">
    <div class="sec-head"><h2>下单</h2></div>
    <div class="row">
      <label>出发<input id="oOrigin" value="北京" size="6"></label>
      <button class="swapbtn" type="button" onclick="swapEnds('oOrigin','oDest')" aria-label="交换出发地和目的地" title="交换出发/到达">⇄</button>
      <label>到达<input id="oDest" value="上海" size="6"></label>
      <label>日期<input id="oDate" type="date"></label>
      <label>车次<input id="oTrain" size="5" placeholder="G1"></label>
      <label>席别<select id="oSeat"></select></label>
      <label>乘客<input id="oPass" size="14" placeholder="空=本人"></label>
      <label>最高价<input id="oMax" type="number" value="0" style="width:72px"></label>
    </div>
    <div id="oSeatDlg"></div>
    <div class="row">
      <button id="btnPrepare" class="btn pri">预览订单</button>
      <button id="btnConfirm" class="btn" disabled>确认下单</button>
    </div>
    <div id="orderMsg" class="hint"></div>
    <div id="orderBox"></div>
  </section>
</div>
</div>
<script>
var SEATS = ["二等座","一等座","商务座","硬座","硬卧","软卧","高级软卧","无座","软座","动卧","一等卧","二等卧"];
function $(id){ return document.getElementById(id); }
function esc(s){ return String(s===undefined||s===null?"":s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;"); }
function pad2(n){ return (n<10?"0":"")+n; }
function ymd(d){ return d.getFullYear()+"-"+pad2(d.getMonth()+1)+"-"+pad2(d.getDate()); }
function swapEnds(a,b){ var t = $(a).value; $(a).value = $(b).value; $(b).value = t; }
function todayPlus(n){ var t=new Date(); t.setDate(t.getDate()+n); return ymd(t); }
function dur(x){ if(!x) return ""; var p=String(x).split(":"); return parseInt(p[0],10)+" 时 "+(p[1]||"00")+" 分"; }
function stateName(s){ return ({waiting:"等待扫码",scanned:"已扫码，请在手机上确认",confirming:"已扫码，正在确认",success:"绑定成功",expired:"二维码已失效",error:"登录失败"})[s] || s; }

var logs = [];
function log(msg){
  var d = new Date();
  var t = pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds());
  logs.unshift(t + "  " + msg);
  if(logs.length > 200) logs.length = 200;
  var box = $("logBox");
  if(box) box.innerHTML = logs.map(function(x){ return '<div class="logline">'+esc(x)+'</div>'; }).join("");
}

function setState(el, text, cls){ el.textContent = text; el.className = cls || "mut"; }

async function api(method, path, body){
  var res = await fetch("/railway/api/" + path, {method: method, headers: {"Content-Type":"application/json"}, body: body===undefined?undefined:JSON.stringify(body)});
  var j = null; try { j = await res.json(); } catch(e){}
  if(!res.ok) throw new Error((j && (j.error || j.detail)) || ("HTTP " + res.status));
  return j;
}

async function checkConn(){
  var s = await api("GET","status");
  setState($("tokenState"), "已连接 · v" + s.version, "ok");
  log("已连接 · v" + s.version);
  return s;
}


var tabs = document.querySelectorAll("#nav button");
tabs.forEach(function(b){
  b.onclick = function(){
    tabs.forEach(function(x){ x.classList.remove("on"); });
    b.classList.add("on");
    document.querySelectorAll("section").forEach(function(s){ s.classList.remove("on"); });
    $("tab-" + b.dataset.tab).classList.add("on");
    if(b.dataset.tab === "tasks") loadTasks();
    else if(b.dataset.tab === "status") loadStatus();
    else if(b.dataset.tab === "account") loadAccStatus();
  };
});

SEATS.forEach(function(s){ ["qSeat","oSeat"].forEach(function(id){ var o = document.createElement("option"); o.value = s; o.textContent = s; $(id).appendChild(o); }); });
["qDate","tDate","oDate"].forEach(function(id){ $(id).value = todayPlus(1); });

function kv(obj){
  var rows = "";
  for(var k in obj){ var v = obj[k]; if(v!==null && typeof v==="object") v = JSON.stringify(v); rows += "<tr><td>"+esc(k)+"</td><td>"+esc(v===undefined?"":v)+"</td></tr>"; }
  return "<table class=kv>"+rows+"</table>";
}

function accountHtml(a){
  if(!a) return "";
  if(!a.bound) return '<span class="dot off"></span>未绑定 12306 账号 <span class="mut">— 扫码后即可下单</span>';
  var ok = a.valid;
  return '<span class="dot '+(ok?"on":"off")+'"></span><b>'+esc(a.name||"")+'</b> <span class="mut">'+esc(a.username||"")+(ok?" · 登录有效":" · 登录已失效，请重新扫码")+(a.updated_at?" · "+esc(a.updated_at):"")+'</span>';
}

async function loadStatus(){
  try{
    var s = await api("GET","status");
    var a = await api("GET","account/status");
    var hooks = s.webhook_config ? Object.keys(s.webhook_config).length : 0;
    var t = '<div class="tiles">'
      + '<div class="tile" title="12306 公开余票查询接口（不用登录）是否可用"><div class="k">查票通道</div><div class="v">'+(s.connected?"正常":"待连接")+'</div><div class="s">'+(s.last_success?("最近成功 "+esc(s.last_success)):"尚未成功查询")+'</div></div>'
      + '<div class="tile"><div class="k">12306 账号</div><div class="v">'+(a.bound?esc(a.name||"—"):"未绑定")+'</div><div class="s">'+(a.bound?(esc(a.username||"")+" · "+(a.valid?"登录有效":"登录已失效")):"去“账号”页扫码")+'</div></div>'
      + '<div class="tile" title="普通监控每 15 分钟查一次；开了自动抢票的任务 2 分钟一轮"><div class="k">监控</div><div class="v">'+esc(s.monitor_minutes)+' 分钟</div><div class="s">自动抢票 2 分钟一轮</div></div>'
      + '<div class="tile" style="cursor:pointer" onclick="openNotify()" title="点这里配置钉钉 / 飞书机器人"><div class="k">通知</div><div class="v">'+(hooks?"已配置":"未配置")+'</div><div class="s">'+(hooks?"下单成功后推送":"点击配置 Webhook")+'</div></div>'
      + '</div>';
    t += '<div class="hint">版本 '+esc(s.version)+' · 北京时间 '+esc(s.beijing_time||"")+'</div>';
    t += '<details class="raw"><summary>原始数据</summary><pre>'+esc(JSON.stringify(s,null,1))+'\n'+esc(JSON.stringify(a,null,1))+'</pre></details>';
    $("statusBox").innerHTML = t;
  }catch(e){ $("statusBox").innerHTML = '<p class="bad">'+esc(e.message)+'</p>'; }
}
$("btnStatus").onclick = loadStatus;

async function openNotify(){
  $("notifyPanel").classList.remove("hidden");
  $("nbMsg").textContent = "";
  try{
    var r = await api("GET","notify");
    var d = r.channels || {};
    $("nbDing").value = (d.dingtalk && d.dingtalk.url) || "";
    $("nbDingSecret").value = (d.dingtalk && d.dingtalk.secret) || "";
    $("nbFeishu").value = (d.feishu && d.feishu.url) || "";
    $("nbFeishuSecret").value = (d.feishu && d.feishu.secret) || "";
  }catch(e){ $("nbMsg").textContent = "出错：" + e.message; }
}
$("btnNotifyClose").onclick = function(){ $("notifyPanel").classList.add("hidden"); };
$("btnNotifySave").onclick = async function(){
  try{
    var body = {
      dingtalk: {url:$("nbDing").value.trim(), secret:$("nbDingSecret").value.trim()},
      feishu: {url:$("nbFeishu").value.trim(), secret:$("nbFeishuSecret").value.trim()}
    };
    var r = await api("POST","notify", body);
    $("nbMsg").textContent = "已保存：" + ((r.saved||[]).join("、") || "（没有配置任何渠道）");
    loadStatus();
  }catch(e){ $("nbMsg").textContent = "出错：" + e.message; }
};
$("btnNotifyTestDing").onclick = function(){ notifyTest("dingtalk"); };
$("btnNotifyTestFeishu").onclick = function(){ notifyTest("feishu"); };
async function notifyTest(ch){
  $("nbMsg").textContent = "发送测试消息…";
  try{
    var r = await api("POST","notify/test", {channel: ch});
    $("nbMsg").textContent = r.sent ? ("已向 " + ch + " 发送测试消息") : JSON.stringify(r);
  }catch(e){ $("nbMsg").textContent = "出错：" + e.message; }
}

async function loadAccStatus(){
  try{ var a = await api("GET","account/status"); $("accBox").innerHTML = accountHtml(a); }
  catch(e){ $("accBox").innerHTML = '<p class="bad">'+esc(e.message)+'</p>'; }
}
$("btnAccStatus").onclick = loadAccStatus;

var loginId = null, pollTimer = null;
function stopPoll(){ if(pollTimer){ clearInterval(pollTimer); pollTimer = null; } }

async function pollLogin(){
  if(!loginId) return;
  try{
    var r = await api("POST","account/login/poll",{login_id:loginId});
    var extra = r.state==="success" ? (" · " + (r.username||"") + " " + (r.name||"")) : "";
    setState($("accStatus"), stateName(r.state) + (r.message?"："+r.message:"") + extra, r.state==="success"?"ok":"mut");
    if(r.state==="success"||r.state==="expired"||r.state==="error"){
      stopPoll();
      if(r.state==="success"){ loginId = null; $("qrBox").innerHTML = ""; loadAccStatus(); }
    }
  }catch(e){ setState($("accStatus"), e.message, "bad"); stopPoll(); }
}

$("btnQr").onclick = async function(){
  try{
    stopPoll(); $("qrBox").innerHTML = "";
    setState($("accStatus"), "正在获取二维码…", "mut");
    var r = await api("POST","account/login/start",{});
    loginId = r.login_id;
    $("qrBox").innerHTML = '<img id="qr" src="data:image/png;base64,' + r.image_base64 + '"><p>' + esc(r.guide||"") + '</p>';
    setState($("accStatus"), "等待扫码…", "mut");
    pollTimer = setInterval(pollLogin, 2000);
  }catch(e){ setState($("accStatus"), e.message, "bad"); }
};

$("btnLogout").onclick = async function(){
  if(!confirm("确定解绑 12306 账号？")) return;
  try{ await api("POST","account/logout",{}); $("qrBox").innerHTML=""; $("passBox").innerHTML=""; $("accBox").innerHTML = accountHtml({bound:false}); setState($("accStatus"), "已解绑", "ok"); }
  catch(e){ setState($("accStatus"), e.message, "bad"); }
};

$("btnPending").onclick = async function(){
  $("passBox").innerHTML = '<p class="hint">查询中…</p>';
  try{
    var r = await api("GET","account/pending_orders");
    var os = r.orders || [];
    if(!os.length){ $("passBox").innerHTML = '<p class="hint">没有未完成订单</p>'; return; }
    var h = '<table class="list"><tr><th>订单号</th><th>车次</th><th>日期</th><th>区间</th><th>席别</th><th>乘客</th><th>金额</th></tr>';
    os.forEach(function(o){ h += '<tr><td>'+esc(o.order_id)+'</td><td>'+esc(o.train||"")+'</td><td>'+esc(o.date||"")+'</td><td>'+esc(o.from||"")+' → '+esc(o.to||"")+'</td><td>'+esc(o.seat||"")+'</td><td>'+esc(o.passenger||"")+'</td><td>¥'+esc(o.price)+'</td></tr>'; });
    $("passBox").innerHTML = h + '</table><p class="hint">请到 12306 App“未完成订单”里支付或取消。</p>';
  }catch(e){ $("passBox").innerHTML = '<p class="bad">'+esc(e.message)+'</p>'; }
};

$("btnPassengers").onclick = async function(){
  $("passBox").innerHTML = '<p class="hint">加载中…</p>';
  try{
    var r = await api("GET","account/passengers");
    var ps = r.passengers || [];
    if(!ps.length){ $("passBox").innerHTML = '<p class="hint">没有常用联系人</p>'; return; }
    var h = '<table class="list"><tr><th>姓名</th><th>类型</th><th>证件</th><th>手机</th><th>本人</th></tr>';
    ps.forEach(function(p){ h += '<tr><td>'+esc(p.name)+'</td><td>'+esc(p.passenger_type)+'</td><td>'+esc(p.id_masked)+'</td><td>'+esc(p.phone_masked)+'</td><td>'+(p.self?"是":"")+'</td></tr>'; });
    $("passBox").innerHTML = h + '</table>';
  }catch(e){ $("passBox").innerHTML = '<p class="bad">'+esc(e.message)+'</p>'; }
};

function queryPayload(offset){
  return {origin:$("qOrigin").value.trim(), destination:$("qDest").value.trim(), date:$("qDate").value, seat:$("qSeat").value, start:$("qStart").value.trim()||"00:00", end:$("qEnd").value.trim()||"23:59", train:$("qTrain").value.trim(), only_available:$("qOnly").checked, max_price:Number($("qMax").value)||0, sort_by:$("qSort").value, offset:offset||0, limit:20};
}

async function doQuery(offset){
  $("qMsg").textContent = "查询中…"; $("qDetail").innerHTML = "";
  try{
    var r = await api("POST","trains/query", queryPayload(offset));
    var rows = r.trains || [];
    if(!rows.length){ $("qResult").innerHTML = ""; $("qMsg").textContent = "没有符合条件的车次"; return; }
    var h = '<div class="board"><div class="thead"><span><input type="checkbox" id="pickAll"></span><span>车次</span><span>出发</span><span>历时</span><span>到达</span><span>'+esc(r.seat)+'</span><span></span></div>';
    rows.forEach(function(t){
      var seat = (t.available?"<b>有</b>":"<b class=n>无</b>")
        + (t.price_yuan!=null?("<em>¥"+t.price_yuan+"</em>"):"")
        + (t.bookable===false?"<i>不可订</i>":"");
      h += '<div class="trow">'
        + '<span><input type="checkbox" class="pick" value="'+esc(t.train)+'"></span>'
        + '<span class="tcode">'+esc(t.train)+'</span>'
        + '<span class="ttime"><b>'+esc(t.departure)+'</b><i>'+esc(t.origin||"")+'</i></span>'
        + '<span class="tdur">'+esc(dur(t.duration))+'</span>'
        + '<span class="ttime"><b>'+esc(t.arrival||"")+'</b><i>'+esc(t.destination||"")+'</i></span>'
        + '<span class="tseat">'+seat+'</span>'
        + '<span class="tops"><button class="link" onclick="trainDetail(\''+t.train+'\')">详情</button><button class="link" onclick="useMonitor(\''+t.train+'\')">监控</button><button class="link" onclick="useTrain(\''+t.train+'\')">下单</button></span>'
        + '</div>';
    });
    $("qResult").innerHTML = h + '</div>' + '<div class="row"><button id="btnPickMonitor" class="btn">监控所选车次</button><span id="qPickMsg" class="hint"></span></div>';
    $("pickAll").onchange = function(){ var on = this.checked; document.querySelectorAll(".pick").forEach(function(c){ c.checked = on; }); };
    $("btnPickMonitor").onclick = submitPicked;
    var msg = r.total + " 个车次 · 有票 " + r.available + (r.checked_at?(" · 查询于 "+esc(r.checked_at)):"");
    if(offset) msg += " · 从第 "+(offset+1)+" 条起";
    $("qMsg").textContent = msg;
    if(r.next_offset){
      var nb = document.createElement("button"); nb.className = "btn"; nb.textContent = "下一页";
      nb.onclick = function(){ doQuery(r.next_offset); };
      $("qResult").appendChild(nb);
    }
  }catch(e){ $("qMsg").textContent = "出错：" + e.message; $("qResult").innerHTML = ""; }
}
async function submitPicked(){
  var codes = [];
  document.querySelectorAll(".pick:checked").forEach(function(c){ codes.push(c.value); });
  if(!codes.length){ $("qPickMsg").textContent = "先勾选车次"; return; }
  try{
    var body = {origin:$("qOrigin").value.trim(), destination:$("qDest").value.trim(), date:$("qDate").value, seat:$("qSeat").value, start:$("qStart").value.trim()||"00:00", end:$("qEnd").value.trim()||"23:59", train:codes.join(","), max_price:Number($("qMax").value)||0, monitor:true, auto_order:false, passengers:"", seat_pref:""};
    var r = await api("POST","tasks", body);
    $("qPickMsg").textContent = "已创建监控 #" + r.id + " · " + r.status + "（" + codes.join(" ") + "）";
    document.querySelector("#nav button[data-tab=tasks]").click();
    loadTasks();
  }catch(e){ $("qPickMsg").textContent = "出错：" + e.message; }
}

$("btnQuery").onclick = function(){ doQuery(0); };

async function trainDetail(code){
  try{
    $("qDetail").innerHTML = '<p class="hint">加载车次…</p>';
    var r = await api("POST","trains/details",{origin:$("qOrigin").value.trim(), destination:$("qDest").value.trim(), date:$("qDate").value, train:code});
    $("qDetail").innerHTML = '<div class="sec-head"><h2>'+esc(r.train)+'</h2></div><pre>'+esc(JSON.stringify(r,null,1))+'</pre>';
  }catch(e){ $("qDetail").innerHTML = '<p class="bad">'+esc(e.message)+'</p>'; }
}

$("btnSale").onclick = async function(){
  try{
    $("qDetail").innerHTML = '<p class="hint">查询起售时间…</p>';
    var r = await api("POST","trains/sale_time",{station:$("qOrigin").value.trim(), date:$("qDate").value});
    $("qDetail").innerHTML = '<div class="sec-head"><h2>起售时间</h2></div><pre>'+esc(JSON.stringify(r,null,1))+'</pre>';
  }catch(e){ $("qDetail").innerHTML = '<p class="bad">'+esc(e.message)+'</p>'; }
};

function useMonitor(code){
  document.querySelector("#nav button[data-tab=tasks]").click();
  $("tOrigin").value = $("qOrigin").value; $("tDest").value = $("qDest").value; $("tDate").value = $("qDate").value;
  pool = [code]; chosenSeat = ""; chosenPref = "";
  renderPool();
  poolSeats().then(function(){ var want = $("qSeat").value; if(seatPool[want]) chooseSeat(want); });
}
function useTrain(code){
  $("oTrain").value = code;
  $("oOrigin").value = $("qOrigin").value; $("oDest").value = $("qDest").value;
  $("oDate").value = $("qDate").value; $("oSeat").value = $("qSeat").value;
  document.querySelector("#nav button[data-tab=order]").click();
}

var lastTasks = [], selectedTask = null;

function taskCls(t){
  return (t.status==="监控中"||t.status==="等待预售"||t.status==="等待起售") ? "run"
    : (t.status==="已下单" ? "done"
    : ((t.status==="需处理订单"||t.status==="等待开枪") ? "warn"
    : (t.status==="已暂停" ? "off" : "dead")));
}

function renderTaskList(){
  var ts = lastTasks || [];
  if(!ts.length){ $("taskList").innerHTML = '<p class="hint">还没有抢票任务。</p>'; $("taskOps").innerHTML = ""; return; }
  $("taskList").innerHTML = ts.map(function(t){
    var live = (t.status==="监控中"||t.status==="等待预售"||t.status==="等待起售"||t.status==="等待开枪");
    var sw = "";
    if(live) sw = '<button class="tsw" onclick="event.stopPropagation();taskAct('+t.id+',\'pause\')">暂停</button>';
    else if(t.status==="已暂停"||t.status==="未启动") sw = '<button class="tsw" onclick="event.stopPropagation();taskAct('+t.id+',\'start\')">开始</button>';
    return '<div class="tcomp'+(selectedTask===t.id?' on':'')+'" onclick="selectTask('+t.id+')">'
      + '<span class="trt">'+esc(t.origin)+' → '+esc(t.destination)+'</span>'
      + '<span class="tstate"><span class="state '+taskCls(t)+'">'+esc(t.status)+'</span>'+sw+'</span></div>';
  }).join("");
  renderTaskOps();
}

function renderTaskOps(){
  var t = null;
  (lastTasks||[]).forEach(function(x){ if(x.id === selectedTask) t = x; });
  if(!t){ $("taskOps").innerHTML = ""; return; }
  var live = (t.status==="监控中"||t.status==="等待预售"||t.status==="等待起售"||t.status==="已暂停"||t.status==="等待开枪");
  var ops = '<button class="link" onclick="taskDetail('+t.id+')">详情</button>';
  if(live){
    ops += '<button class="link" onclick="toggleAuto('+t.id+','+(t.auto_order?0:1)+')">'+(t.auto_order?"关自动":"开自动")+'</button>';
    ops += '<button class="link danger" onclick="taskAct('+t.id+',\'cancel\')">取消</button>';
  }
  $("taskOps").innerHTML = ops;
}

function selectTask(id){
  selectedTask = (selectedTask === id) ? null : id;
  renderTaskList();
  if(selectedTask){ taskDetail(selectedTask); }
  else { $("taskDetail").classList.add("hidden"); }
}

async function loadTasks(){
  try{
    var r = await api("GET","tasks");
    lastTasks = r.tasks || [];
    renderTaskList();
  }catch(e){ $("taskList").innerHTML = '<p class="bad">'+esc(e.message)+'</p>'; }
}
$("btnTasks").onclick = loadTasks;

async function taskAct(id, act){
  try{ await api("POST","tasks/"+id+"/"+act, {}); $("taskMsg").textContent = ""; log("任务 #" + id + " " + act); loadTasks(); }
  catch(e){ $("taskMsg").textContent = "出错：" + e.message; }
}

async function taskDetail(id){
  try{
    var r = await api("GET","tasks/"+id);
    var d = $("taskDetail");
    d.classList.remove("hidden");
    d.textContent = JSON.stringify(r, null, 1);
  }catch(e){ $("taskMsg").textContent = "出错：" + e.message; }
}

async function toggleAuto(id, on){
  var pax = "";
  if(on){ pax = prompt("自动抢票的乘车人（逗号分隔，留空=本人）：", ""); if(pax===null) return; }
  try{
    await api("POST","tasks/"+id+"/update", on ? {auto_order:true, passengers:pax} : {auto_order:false});
    $("taskMsg").textContent = on ? "已开启自动抢票" : "已关闭自动抢票";
    loadTasks();
  }catch(e){ $("taskMsg").textContent = "出错：" + e.message; }
}

var pool = [], chosenSeat = "", chosenPref = "";
var BEDS = ["硬卧","软卧","高级软卧","动卧","一等卧","二等卧"];
var SEATCLASS = ["二等座","一等座","商务座","软座"];
var seatPool = {};

function renderPool(){
  var box = $("poolBox");
  if(!pool.length){ box.innerHTML = "（空 — 搜索后勾选车次加入）"; }
  else { box.innerHTML = pool.map(function(c){ return '<span class="chip">'+esc(c)+'<button class="link" onclick="poolRemove(\''+c+'\')">×</button></span>'; }).join(" "); }
}
function poolAdd(code){ if(pool.indexOf(code)<0) pool.push(code); renderPool(); log("加入候选池 " + code); poolSeats(); }
function poolRemove(code){ pool = pool.filter(function(c){ return c !== code; }); renderPool(); log("移出候选池 " + code); poolSeats(); }
$("btnPoolClear").onclick = function(){ pool = []; chosenSeat = ""; chosenPref = ""; seatPool = {}; resetSeatState("t"); renderPool(); renderSeatPick(); log("清空候选池"); poolSeats(); };

async function poolSeats(){
  if(!pool.length){ seatPool = {}; chosenSeat = ""; chosenPref = ""; renderSeatPick(); return; }
  $("seatPick").innerHTML = '<span class="hint">正在读取所选车次的席别…</span>';
  var seats = {};
  var n = Math.min(pool.length, 6);
  for(var i=0;i<n;i++){
    try{
      var d = await api("POST","trains/details",{origin:$("tOrigin").value.trim(), destination:$("tDest").value.trim(), date:$("tDate").value, train:pool[i]});
      var ss = d.seats || {};
      for(var name in ss){
        var x = ss[name] || {};
        if(!seats[name]) seats[name] = {available:false, price:null};
        if(x.available) seats[name].available = true;
        if(seats[name].price === null && x.price_yuan != null) seats[name].price = x.price_yuan;
      }
    }catch(e){}
  }
  seatPool = seats;
  log("读取席别：" + (Object.keys(seats).join("、") || "无"));
  if(chosenSeat && !seats[chosenSeat]){ chosenSeat = ""; chosenPref = ""; }
  renderSeatPick();
}

function renderSeatPick(){
  if(!pool.length){ $("seatPick").innerHTML = ""; $("posPick").innerHTML = ""; return; }
  var names = Object.keys(seatPool);
  if(!names.length){ $("seatPick").innerHTML = '<span class="hint">没取到席别，点候选池里的车次可重试</span>'; $("posPick").innerHTML = ""; return; }
  var h = '<span class="hint">选席别</span> ';
  names.forEach(function(nm){
    var s = seatPool[nm];
    h += '<button class="chipbtn'+(chosenSeat===nm?' on':'')+'" onclick="chooseSeat(\''+nm+'\')">'+esc(nm)+'<span class="mut">'+(s.available?' 有':' 无')+(s.price!=null?' ¥'+s.price:'')+'</span></button> ';
  });
  $("seatPick").innerHTML = h;
  refreshSeatUi("t");
}

var TS = {letters:[], beds:{"下铺":0,"中铺":0,"上铺":0}, jy:false};
var OS = {letters:[], beds:{"下铺":0,"中铺":0,"上铺":0}, jy:false};
var SEATMAP = {
  "一等座": {prefix:"1", left:["A","C"], right:["D","F"]},
  "二等座": {prefix:"2", left:["A","B","C"], right:["D","F"]},
  "商务座": {prefix:"3", left:["A","C"], right:["F"]},
  "特等座": {prefix:"3", left:["A","C"], right:["F"]}
};
var BEDMAP = {
  "硬卧":["下铺","中铺","上铺"], "二等卧":["下铺","中铺","上铺"],
  "软卧":["下铺","上铺"], "一等卧":["下铺","上铺"], "动卧":["下铺","上铺"], "高级软卧":["下铺","上铺"]
};

function seatLimit(which){
  var raw = which === "t" ? $("tPass").value : $("oPass").value;
  var n = String(raw).split(/[,，]/).filter(function(s){ return s.trim(); }).length;
  return Math.max(1, Math.min(n, 4));
}

function seatLetterBtn(L, st, which){
  var on = st.letters.indexOf(L) >= 0;
  return '<button class="seatbtn'+(on?' on':'')+'" onclick="toggleLetter(\''+which+'\',\''+L+'\')">'+L+'</button>';
}

function seatDialogHtml(seat, st, which){
  var sm = SEATMAP[seat], bd = BEDMAP[seat];
  if(!sm && !bd) return '<span class="hint">'+esc(seat)+' 不支持选座/选铺，系统随机分配</span>';
  var lim = seatLimit(which);
  var h = '<div class="seatdlg">';
  if(sm){
    h += '<div class="sdhead"><b>'+esc(seat)+'</b> <span class="mut">已选座 '+st.letters.length+' / '+lim+'（可多选）</span></div>';
    h += '<div class="sdrow"><span class="mut">窗</span>';
    sm.left.forEach(function(L){ h += seatLetterBtn(L, st, which); });
    h += '<span class="sdaisle">过道</span>';
    sm.right.forEach(function(L){ h += seatLetterBtn(L, st, which); });
    h += '<span class="mut">窗</span></div>';
  } else {
    var tot = st.beds["下铺"] + st.beds["中铺"] + st.beds["上铺"];
    h += '<div class="sdhead"><b>'+esc(seat)+'</b> <span class="mut">已选铺 '+tot+' / '+lim+'</span></div><div class="sdrow">';
    bd.forEach(function(lbl){
      h += '<span class="bedcell"><span class="mut">'+esc(lbl)+'</span>'
        + '<button class="mini" onclick="bedStep(\''+which+'\',\''+lbl+'\',-1)">−</button>'
        + '<b>'+st.beds[lbl]+'</b>'
        + '<button class="mini" onclick="bedStep(\''+which+'\',\''+lbl+'\',1)">+</button></span>';
    });
    h += '</div>';
  }
  h += '<label class="check" style="margin-top:6px"><input type="checkbox" '+(st.jy?'checked':'')+' onchange="setJy(\''+which+'\', this.checked)"> 优先分配静音车厢（如有）</label>';
  h += '</div>';
  return h;
}

function toggleLetter(which, L){
  var st = which === "t" ? TS : OS;
  var i = st.letters.indexOf(L);
  if(i >= 0) st.letters.splice(i, 1);
  else {
    st.letters.push(L);
    while(st.letters.length > seatLimit(which)) st.letters.shift();
  }
  refreshSeatUi(which);
  log("选座：" + ((which === "t") ? chosenPref : seatPrefJson($("oSeat").value, OS)) + " " + L);
}

function bedStep(which, lbl, d){
  var st = which === "t" ? TS : OS;
  var tot = st.beds["下铺"] + st.beds["中铺"] + st.beds["上铺"];
  if(d > 0 && tot >= seatLimit(which)) return;
  st.beds[lbl] = Math.max(0, st.beds[lbl] + d);
  refreshSeatUi(which);
  log("选铺：" + lbl + " " + st.beds[lbl]);
}

function setJy(which, on){ (which === "t" ? TS : OS).jy = !!on; refreshSeatUi(which); }

function seatPrefJson(seat, st){
  var sm = SEATMAP[seat];
  if(sm){
    var ch = st.letters.map(function(L){ return sm.prefix + L; }).join("");
    if(!ch && !st.jy) return "";
    return JSON.stringify({choose: ch, jy: st.jy ? "J" : ""});
  }
  if(BEDMAP[seat]){
    var d = String(st.beds["下铺"]||0) + String(st.beds["中铺"]||0) + String(st.beds["上铺"]||0);
    if(d === "000") return "";
    return JSON.stringify({detail: d});
  }
  return "";
}

function refreshSeatUi(which){
  if(which === "t"){
    $("posPick").innerHTML = chosenSeat ? seatDialogHtml(chosenSeat, TS, "t") : "";
    chosenPref = chosenSeat ? seatPrefJson(chosenSeat, TS) : "";
  } else {
    $("oSeatDlg").innerHTML = seatDialogHtml($("oSeat").value, OS, "o");
  }
}

function resetSeatState(which){
  var st = {letters:[], beds:{"下铺":0,"中铺":0,"上铺":0}, jy:false};
  if(which === "t") TS = st; else OS = st;
}

function chooseSeat(nm){ chosenSeat = nm; chosenPref = ""; resetSeatState("t"); log("选席别 " + nm); renderSeatPick(); }

async function pickSearch(){
  $("pickMsg").textContent = "搜索中…"; $("pickResult").innerHTML = "";
  try{
    var r = await api("POST","trains/query",{origin:$("tOrigin").value.trim(), destination:$("tDest").value.trim(), date:$("tDate").value, seat:"二等座", start:$("tStart").value.trim()||"00:00", end:$("tEnd").value.trim()||"23:59", limit:20});
    var rows = r.trains || [];
    if(!rows.length){ $("pickMsg").textContent = "没有符合条件的车次"; return; }
    var h = '<div class="board"><div class="thead"><span></span><span>车次</span><span>出发</span><span>历时</span><span>到达</span><span></span><span></span></div>';
    rows.forEach(function(t){
      var on = pool.indexOf(t.train) >= 0 ? " checked" : "";
      h += '<div class="trow">'
        + '<span><input type="checkbox" class="poolpick" value="'+esc(t.train)+'"'+on+'></span>'
        + '<span class="tcode">'+esc(t.train)+'</span>'
        + '<span class="ttime"><b>'+esc(t.departure)+'</b><i>'+esc(t.origin||"")+'</i></span>'
        + '<span class="tdur">'+esc(dur(t.duration))+'</span>'
        + '<span class="ttime"><b>'+esc(t.arrival||"")+'</b><i>'+esc(t.destination||"")+'</i></span>'
        + '<span class="tseat"></span>'
        + '<span class="tops"><button class="link" onclick="poolAdd(\''+t.train+'\')">+ 候选池</button></span>'
        + '</div>';
    });
    $("pickResult").innerHTML = h + '</div>';
    document.querySelectorAll(".poolpick").forEach(function(c){ c.onchange = function(){ if(this.checked) poolAdd(this.value); else poolRemove(this.value); }; });
    $("pickMsg").textContent = r.total + " 个车次 · 勾选要抢的加入候选池（再看它的席别）";
    log("搜索 " + $("tOrigin").value.trim() + "→" + $("tDest").value.trim() + " " + $("tDate").value + " → " + r.total + " 个车次");
  }catch(e){ $("pickMsg").textContent = "出错：" + e.message; }
}
$("btnPickSearch").onclick = pickSearch;

$("btnAddTask").onclick = async function(){
  try{
    if(!pool.length){ $("taskMsg").textContent = "请先搜索并勾选车次加入候选池"; return; }
    if(!chosenSeat){ $("taskMsg").textContent = "请先选席别（候选池下面那排）"; return; }
    var body = {origin:$("tOrigin").value.trim(), destination:$("tDest").value.trim(), date:$("tDate").value, seat:chosenSeat, start:$("tStart").value.trim(), end:$("tEnd").value.trim(), train:pool.join(","), max_price:Number($("tMax").value)||0, monitor:true, auto_order:$("tAuto").checked, passengers:$("tPass").value.trim(), seat_pref:chosenPref, fire_at:$("tFire").value, fallback:$("tFallback").checked};
    var r = await api("POST","tasks", body);
    $("taskMsg").textContent = "任务 #" + r.id + " · " + r.status + (r.auto_order ? " · 自动抢票" : "");
    log("创建任务 #" + r.id + " " + r.status + (r.auto_order ? " 自动抢票" : "") + " 车次 " + pool.join(",") + " 席别 " + chosenSeat);
    pool = []; chosenSeat = ""; chosenPref = ""; seatPool = {}; resetSeatState("t");
    renderPool(); renderSeatPick(); $("pickResult").innerHTML = ""; $("pickMsg").textContent = "";
    loadTasks();
  }catch(e){ $("taskMsg").textContent = "出错：" + e.message; }
};

var confirmToken = null;
$("btnPrepare").onclick = async function(){
  try{
    confirmToken = null; $("btnConfirm").disabled = true;
    $("orderMsg").textContent = "预览中…";
    var names = $("oPass").value.split(/[,，]/).map(function(s){ return s.trim(); }).filter(Boolean);
    var body = {origin:$("oOrigin").value.trim(), destination:$("oDest").value.trim(), date:$("oDate").value, train:$("oTrain").value.trim().toUpperCase(), seat:$("oSeat").value, passenger_names:names, max_price:Number($("oMax").value)||0, seat_pref:seatPrefJson($("oSeat").value, OS)};
    var r = await api("POST","orders/prepare", body);
    confirmToken = r.confirm_token;
    $("orderMsg").textContent = "请核对摘要，确认后点“确认下单”（5 分钟内有效）";
    $("orderBox").innerHTML = kv(r.summary) + '<details class="raw"><summary>原始数据</summary><pre>'+esc(JSON.stringify(r,null,1))+'</pre></details>';
    $("btnConfirm").disabled = false;
  }catch(e){ $("orderMsg").textContent = "出错：" + e.message; }
};

$("btnConfirm").onclick = async function(){
  if(!confirmToken) return;
  if(!confirm("确认提交 12306 订单？提交后需在 12306 完成支付。")) return;
  try{
    $("btnConfirm").disabled = true;
    $("orderMsg").textContent = "提交中…";
    var r = await api("POST","orders/confirm",{confirm_token:confirmToken});
    $("orderMsg").textContent = r.state==="ordered" ? ("下单成功 · 订单号 " + r.order_id + " · " + (r.next||"")) : JSON.stringify(r);
    $("orderBox").innerHTML = '<pre>'+esc(JSON.stringify(r,null,1))+'</pre>';
    confirmToken = null;
  }catch(e){ $("orderMsg").textContent = "出错：" + e.message; $("btnConfirm").disabled = false; }
};

$("oSeat").onchange = function(){ resetSeatState("o"); refreshSeatUi("o"); };
$("tPass").addEventListener("change", function(){ refreshSeatUi("t"); });
$("oPass").addEventListener("change", function(){ refreshSeatUi("o"); });
refreshSeatUi("o");

checkConn().then(function(){ loadStatus(); }).catch(function(e){ setState($("tokenState"), "连接失败", "bad"); });
</script>
</body>
</html>
"""
