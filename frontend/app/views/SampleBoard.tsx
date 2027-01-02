import type {Board,Task} from "./Work";
import s from "./Work.module.css";

const briefs=[
 ["雪松夜雨 · 上新首屏定稿","设计部","保留深蓝瓶身与雪山夜景，首屏只展示品名、香型和 450 mL 规格。"],
 ["青柚晨露 · 渠道补货建议","供应链","按华东、华南两个仓分别列出安全库存和预计到货日期，优先核对泵装。"],
 ["桂花微风 · 直播开场稿","内容部","开场用桂花香气引出秋日洗护场景，控制在 30 秒内，附两条互动问题。"],
 ["洗护系列 · 竞品评论归类","电商部","按香型、起泡、冲洗和包装四类归纳高频问题，分开记录正面与负面体验。"],
 ["新品体验装 · 询价对比","采购部","按 30 mL 和 50 mL 两个规格拆分单价、开模费、起订量和交期。"],
 ["会员日 · 短信文案","运营部","晚间提醒采用「今晚留一点时间给自己，三款洗护香型等你来选」，附活动入口。"],
 ["双瓶礼盒 · 货架陈列方案","设计部","绿色瓶身居左，深蓝瓶身居右，中间放置试香卡，标价签与货架前沿齐平。"],
 ["经销商 · 培训提纲","销售部","培训分为产品辨识、使用方法、顾客问答三段，结尾加入门店实操检查。"],
 ["香型选择 · 客服问答","客服部","偏好清新选青柚，偏好花香选桂花，偏好冷调木香选雪松。询问香型偏好后再推荐。"],
 ["门店海报 · 文案复核","内容部","删除未经核实的功效数字，保留香型、规格和使用场景。"],
 ["电商周报 · 退货原因复盘","电商部","将漏液和外盒挤压分开统计，给仓库补充泵头锁扣的出库检查项。"],
 ["渠道对账 · 差异说明","财务部","按结算单号匹配回款记录，把跨期到账与退款冲抵单独列示。"],
 ["旅行装 · 包材确认","供应链","核对瓶盖密封、背标可读性与运输箱装箱数，记录打样反馈。"],
 ["春季洗护 · 拍摄清单","设计部","准备白底主图、泵头特写和浴室自然光场景各一组，三款产品统一机位。"],
 ["试用反馈 · 回访提纲","客服部","先记录使用频次与香型偏好，再询问按压手感和冲洗体验。"],
 ["联名套装 · 档期确认","运营部","等待合作方确认包装打样时间，暂缓排期。"]
];

// Read-only, derived from Beijing dates. Never store these IDs in the work service.
export function sampleBoard(real:Board):Board {
 const today=Date.now()+8*3600000;
 const at=(offset:number,hour:number)=>new Date(today+offset*86400000).toISOString().slice(0,10)+"T"+String(hour).padStart(2,"0")+":30:00+08:00";
 const items:Task[]=[];
 function add(index:number,offset:number,status:string,mine:boolean,draft="",suffix=""){
   const [name,unitName,criteria]=briefs[index];
   const person=mine?real.me.username:["林晓","陈宇","周晴","许安","小夏","沈悦"][index%6];
   const id="sample-"+items.length;
   const assignee=mine?real.me.id:"person-"+person;
   const submitted=["approved","submitted"].includes(status);
   const by=mine?"陈明":real.me.username;
   const events=[{at:at(Math.min(offset-1,-1),9),by,label:"交办任务"}];
   if(status!=="pending") events.push({at:at(Math.min(offset-1,-1),11),by:person,label:"接单并整理资料"});
   if(submitted) events.push({at:at(offset,14),by:person,label:"提交交付稿"});
   if(status==="approved") events.push({at:at(offset,16),by,label:"通过验收"});
   items.push({id,title:name+suffix,unitName,unit:unitName,criteria,due:at(offset,16+index%5),status,
     mine,person,assignee,creatorName:by,creator:mine?"lead":real.me.id,receiver:mine?"lead":real.me.id,
     receiverName:by,review:!mine,manage:!mine,parent:"",revision:1,children:[],events,
     draft:draft?{state:draft,text:criteria,expires:0}:null,
     versions:submitted?[{number:1,at:at(offset,14),author:assignee,by:person,text:criteria,filename:""}]:[]});
 }
 add(0,0,"active",true,"ready");
 add(1,0,"pending",true);
 add(2,0,"active",true,"running");
 add(3,1,"active",true,"running");
 add(4,1,"active",true,"ready");
 add(5,1,"active",true,"confirmed");
 add(6,-1,"submitted",false);
 add(7,-2,"submitted",false);
 for(let i=8;i<15;i++)add(i,i-6,i%2?"active":"pending",i===9||i===12);
 add(15,-3,"cancelled",false);
 const rounds=[" · 初稿"," · 复核"," · 定稿"];
 let n=0;
 [1,3,2,4,2,1,3,2,1,2,1,3,1,2].forEach((count,d)=>{
   for(let i=0;i<count;i++,n++)add(5+n%10,-d-1,"approved",true,rounds[2-Math.floor(n/10)]);
 });
 return {me:real.me,people:real.people,items,jobs:items.filter(t=>t.draft?.state==="running").map(t=>({
   id:t.id,task:t.id,title:t.title,status:"working",notice:t.unitName+" · "+t.due.slice(5,16).replace("T"," ")+" 截止",unread:false
 }))};
}

export function SampleDetail({task,label}:{task:Task;label:string}){
 return <div className={s.stack}>
   <p>演示数据 · 仅供预览，不会实际派发或执行</p>
   <h2>{task.title}</h2>
   <p>{task.unitName} · {task.person} 负责 · {task.receiverName} 验收</p>
   <b>{label}　{task.due.slice(0,16).replace("T"," ")} 截止</b>
   <h3>{task.versions.length?"正式交付 · v1":task.draft?.state==="ready"?"小秘草稿":"任务要求"}</h3>
   <article>{task.criteria}</article>
   <h3>任务动态</h3>
   {task.events.map(e=><p key={e.at}>{e.at.slice(5,16).replace("T"," ")}　{e.by} · {e.label}</p>)}
 </div>;
}
