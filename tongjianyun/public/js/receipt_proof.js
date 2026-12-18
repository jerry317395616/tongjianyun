(() => {
    "use strict";
    async function call(method,args){
        const res=await frappe.call({method:"tongjianyun.tongjianyun_supervision.receipts."+method,type:"POST",args});
        if(res.exc||!res.message)throw new Error("原件不可用");
        return res.message;
    }
    function open(root,identity,allowDownload){
        const dialog=document.createElement("dialog");
        dialog.className="rx-proof";
        dialog.setAttribute("aria-label","入库票证预览");
        dialog.innerHTML=`<header><b>票证预览</b><div>
            <button data-op="minus" aria-label="缩小">−</button><span data-zoom>100%</span><button data-op="plus" aria-label="放大">＋</button>
            ${allowDownload?'<button data-op="save" class="primary">下载原件</button>':""}
            <button data-op="close">关闭</button></div></header>
            <div class="rx-paper"></div><footer><button data-op="prev">上一页</button><span data-counter></span><button data-op="next">下一页</button></footer>`;
        root.append(dialog);
        const $=q=>dialog.querySelector(q),paper=$(".rx-paper");
        let page=1,count=1,scale=1,busy=false;
        const paint=()=>{
            $('[data-op="prev"]').disabled=busy||page<=1;
            $('[data-op="next"]').disabled=busy||page>=count;
            $("[data-counter]").textContent=page+" / "+count;
            $("[data-zoom]").textContent=Math.round(scale*100)+"%";
            if($("img"))$("img").style.width=(scale*100)+"%";
        };
        async function load(num){
            if(busy)return;
            busy=true;paint();paper.textContent="正在核对原件…";
            try{
                const d=await call("preview",{...identity,page:num});
                if(!dialog.open)return;
                page=d.page;count=d.pages;scale=1;
                const img=new Image();
                img.src="data:image/jpeg;base64,"+d.content;img.alt="票证第 "+page+" 页";
                paper.replaceChildren(img);paper.scrollTop=paper.scrollLeft=0;
            }catch{paper.textContent="预览失败，请核对学校权限或原件。";}
            finally{busy=false;paint();}
        }
        async function save(button){
            button.disabled=true;
            try{
                const d=await call("original",identity);
                if(!dialog.open)return;
                const ext={"application/pdf":"pdf","image/png":"png","image/jpeg":"jpg","image/webp":"webp"}[d.mime];
                if(!ext)throw new Error();
                const link=document.createElement("a");
                link.href=URL.createObjectURL(new Blob([Uint8Array.from(atob(d.content),c=>c.charCodeAt(0))],{type:d.mime}));
                link.download="入库票证-"+identity.name+"."+ext;
                link.click();setTimeout(()=>URL.revokeObjectURL(link.href),4000);
            }catch{frappe.show_alert({message:"下载失败，请核对下载权限及原件",indicator:"orange"});}
            finally{button.disabled=false;}
        }
        dialog.onclick=e=>{
            const b=e.target.closest("[data-op]");if(!b)return;
            const op=b.dataset.op;
            if(op==="close")return dialog.close();
            if(op==="save")return save(b);
            if(op==="prev"||op==="next")return load(page+(op==="prev"?-1:1));
            scale=Math.min(4,Math.max(.5,scale+(op==="minus"?-.25:.25)));paint();
        };
        dialog.onclose=()=>dialog.remove();
        dialog.showModal();load(1);
    }
    window.tjyReceiptProof={open};
})();
