from pathlib import Path
import pymupdf as pdf
base=Path(__file__).resolve().parent.parent/'成品'
proof=base.parent/'校样'
proof.mkdir(exist_ok=True)
src=pdf.open(base/'童健云_完整版.pdf')
path=base/'童健云_A3骑马钉拼版.pdf'
assert len(src)==20
doc=pdf.open()
w,h=420/25.4*72,297/25.4*72
orders=[]
for i in range(5):
    orders.extend([(20-2*i,1+2*i),(2+2*i,19-2*i)])
assert sorted(p for pair in orders for p in pair)==list(range(1,21))
for a,b in orders:
    page=doc.new_page(width=w,height=h)
    for j,num in enumerate((a,b)):
        page.show_pdf_page(pdf.Rect(j*w/2,0,(j+1)*w/2,h),src,num-1,keep_proportion=False)
doc.set_metadata(dict(title='童健云 · 20 页宣传册 | A3 双面骑马钉拼版',author='童健云'))
doc.set_toc([[1,'第 %d 张 · %s　%02d / %02d'%(i//2+1,'背面' if i%2 else '正面',a,b),i+1] for i,(a,b) in enumerate(orders)])
doc.save(path,garbage=3,deflate=True)
doc.close()
with pdf.open(path) as d:
    for i,(a,b) in enumerate(orders):
        page=d[i]
        assert abs(page.rect.width-w)<.1 and abs(page.rect.height-h)<.1
        if i in [0,1,8,9]:
            page.get_pixmap(matrix=pdf.Matrix(.49,.49)).save(str(proof/('A3-%d.png'%(i+1))))
        print(i+1,a,b,end=' | ')
print(path.stat().st_size)
