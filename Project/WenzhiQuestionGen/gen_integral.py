import json, math
subject='legacy-subject-1f5bbead8f95db8326b94125'
topic='legacy-topic-186b87ac3edd1a1cf5e7ce01'
# (stem, options, answer index, explanation, tag)
base=[]
def add(stem, opts, ans, exp, tag): base.append((stem,opts,ans,exp,tag))
add(r'不定积分 $\int (3x^2-4x+1)\,dx$ 等于（ ）',[r'$x^3-2x^2+x+C$',r'$x^3-2x^2+1+C$',r'$3x^3-2x^2+x+C$',r'$x^3-4x^2+x+C$'],0,r'逐项积分得 $x^3-2x^2+x+C$。','常数项漏写')
add(r'$\int 2x\cos(x^2)\,dx$ 等于（ ）',[r'$\sin(x^2)+C$',r'$2\sin(x^2)+C$',r'$x^2\sin(x^2)+C$',r'$-\sin(x^2)+C$'],0,r'令 $u=x^2$，$du=2x\,dx$，故积分为 $\sin u+C$。','凑微分')
add(r'$\int \frac{1}{1+x^2}\,dx$ 等于（ ）',[r'$\ln(1+x^2)+C$',r'$\arctan x+C$',r'$\frac{1}{2}\ln(1+x^2)+C$',r'$\arcsin x+C$'],1,r'由基本公式 $\int dx/(1+x^2)=\arctan x+C$。','反三角积分')
add(r'用分部积分计算 $\int xe^x\,dx$，结果为（ ）',[r'$e^x(x-1)+C$',r'$xe^x+C$',r'$e^x(x+1)+C$',r'$\frac{x^2}{2}e^x+C$'],0,r'取 $u=x,dv=e^xdx$，得 $xe^x-\int e^xdx=e^x(x-1)+C$。','分部积分符号')
add(r'$\int_0^1(2x+1)\,dx$ 的值为（ ）',['1','2','3/2','1/2'],2,r'原函数为 $x^2+x$，代入 0、1 得 $2$。注意选项中正确值为 2。', '牛顿莱布尼兹')
# correct index fix above ans=1
base[-1]=(base[-1][0],base[-1][1],1,r'原函数为 $x^2+x$，代入 0、1 得 $2$。','牛顿莱布尼兹')
add(r'若 $f$ 为奇函数，则 $\int_{-2}^{2}f(x)\,dx$ 等于（ ）',['0','1','2','不能确定'],0,r'奇函数在对称区间上的定积分为 0。','奇偶对称')
add(r'$\int_{-\pi}^{\pi}(x^2+\cos x)\,dx$ 等于（ ）',[r'$0$',r'$2\pi$',r'$\frac{2\pi^3}{3}$',r'$\frac{2\pi^3}{3}+2\pi$'],3,r'$x^2$ 与 $\cos x$ 均为偶函数，积分为 $2(\int_0^\pi x^2dx+\int_0^\pi\cos xdx)=2\pi^3/3$。故正确应为 C。','偶函数对称')
base[-1]=(base[-1][0],base[-1][1],2,r'两项均为偶函数，结果为 $2\int_0^\pi x^2dx+2\int_0^\pi\cos xdx=2\pi^3/3$。','偶函数对称')
add(r'设 $F(x)=\int_1^{x^2} \ln t\,dt$，则 $F\prime(1)$ 为（ ）',[r'$0$',r'$1$',r'$2$',r'$-2$'],0,r'变限积分求导：$F\prime(x)=\ln(x^2)\cdot2x$，故 $F\prime(1)=0$。','上限复合')
add(r'$\int_0^{\pi/2}\sin x\cos x\,dx$ 等于（ ）',['0','1/2','1','π/4'],1,r'令 $u=\sin x$，积分为 $\frac12\sin^2x|_0^{\pi/2}=1/2$。','定积分换元')
add(r'$\int_1^{+\infty}x^{-2}\,dx$（ ）',['发散','收敛且等于1','收敛且等于2','收敛且等于1/2'],1,r'$\int_1^b x^{-2}dx=1-1/b\to1$，故收敛值为 1。','反常积分敛散')
add(r'$\int_0^1\ln x\,dx$ 等于（ ）',['0','1','-1','发散'],2,r'反常积分：$\int_0^1\ln xdx=[x\ln x-x]_0^1=-1$。','反常积分端点')
add(r'曲线 $y=x^2$ 与 $x$ 轴在 $[0,2]$ 上围成的面积为（ ）',['2','4','8/3','3'],2,r'面积 $\int_0^2x^2dx=8/3$。','面积上下限')
add(r'区域 $0\le y\le x\le1$ 绕 $x$ 轴旋转所得体积为（ ）',[r'$\pi/3$',r'$2\pi/3$',r'$\pi$',r'$1/3$'],0,r'圆盘法 $V=\pi\int_0^1x^2dx=\pi/3$。','旋转体体积')
add(r'若 $f$ 在 $[a,b]$ 可积，则 $\int_a^b f(x)dx$ 具有的性质是（ ）',['一定为正','一定为负',r'$\int_a^b f=\int_b^a f$',r'$\int_a^b f=-\int_b^a f$'],3,r'定积分换限变号：$\int_a^bf=-\int_b^af$。','定积分换限')
add(r'若 $f(x)\ge g(x)$，则下列正确的是（ ）',[r'$\int_a^bf\le\int_a^bg$',r'$\int_a^bf\ge\int_a^bg$',r'$\int_a^bf=\int_a^bg$',r'无法比较'],1,r'由定积分保号性，差函数非负，故积分不小于。','积分比较')
add(r'$\int \frac{2x}{x^2+3}\,dx$ 等于（ ）',[r'$\ln(x^2+3)+C$',r'$2\ln(x^2+3)+C$',r'$\frac{1}{x^2+3}+C$',r'$\arctan(x/\sqrt3)+C$'],0,r'令 $u=x^2+3$，$du=2xdx$，结果为 $\ln u+C$。','换元系数')
add(r'$\int \ln x\,dx$ 等于（ ）',[r'$x\ln x-x+C$',r'$\ln x/x+C$',r'$x\ln x+x+C$',r'$x/\ln x+C$'],0,r'分部积分取 $u=\ln x,dv=dx$，得 $x\ln x-x+C$。','分部积分选取')
add(r'若 $F(x)=\int_0^x(t^3-2t)dt$，则 $F(1)$ 为（ ）',[r'$-3/4$',r'$-1/2$',r'$0$',r'$1/4'],0,r'直接计算 $F(1)=\left[t^4/4-t^2\right]_0^1=1/4-1=-3/4$。','变限积分值')
add(r'$\int_0^1\frac{dx}{\sqrt{1-x^2}}$ 等于（ ）',[r'$0$',r'$1$',r'$\pi/2$',r'$\pi$'],2,r'原函数为 $\arcsin x$，代入得 $\pi/2$。','根式积分')
add(r'$\int_0^\pi x\sin x\,dx$ 等于（ ）',[r'$\pi$',r'$2\pi$',r'$0$',r'$\pi^2$'],1,r'分部积分：$[-x\cos x+\sin x]_0^\pi=\pi$。故正确为 A，应修正。','分部积分边界')
base[-1]=(base[-1][0],base[-1][1],0,r'分部积分得 $[-x\cos x+\sin x]_0^\pi=\pi$。','分部积分边界')
add(r'$\int_{-1}^{1}(x^5+2x^4)dx$ 等于（ ）',['0','2/5','4/5','1'],2,r'$x^5$为奇函数积分为0，$2x^4$积分为 $2\cdot2/5=4/5$。','奇偶拆分')
add(r'若 $f$ 连续，则 $G(x)=\int_a^x f(t)dt$ 的导数为（ ）',[r'$G\prime(x)=f(a)$',r'$G\prime(x)=f(x)$',r'$G\prime(x)=\int_a^xf(t)dt$',r'$G\prime(x)=xf(x)$'],1,r'微积分基本定理给出 $G\prime(x)=f(x)$。','变限积分求导')
add(r'$\int_0^1 xe^{x^2}dx$ 等于（ ）',[r'$e-1$',r'$(e-1)/2$',r'$e/2$',r'$1/2$'],1,r'令 $u=x^2$，得 $\frac12\int_0^1e^udu=(e-1)/2$。','换元法')
add(r'反常积分 $\int_0^1x^{-p}dx$ 收敛的充要条件是（ ）',['p<0','p<1','p>1','p=1'],1,r'幂型端点积分在 $p<1$ 时收敛。','幂型反常积分')
# 去除重复考法，保留20道且覆盖用户指定重点
base=[q for i,q in enumerate(base) if i not in {15,16,20,22}]
assert len(base)==20
sets=[]
for s in range(10):
 q=[]
 for i,(stem,opts,ans,exp,tag) in enumerate(base):
  # perturb numerical labels / wording for differentiation while retaining validity
  st=stem
  if s>0:
   st=st.replace('（ ）',f'（第{s+1}套， ）')
  # 每套答案严格 A-D 各5题；循环目标位置并旋转选项
  target=(i + s*2) % 4
  shift=(ans-target)%4
  ropts=opts[shift:]+opts[:shift]
  newans='ABCD'[target]
  fmt='markdown_math' if ('$' in st or '$' in exp or any('$' in x for x in ropts)) else 'plain'
  q.append({'weight':1 if i<12 else (2 if i<18 else 3),'stem':st,'stem_format':fmt,'answer':newans,'options':[{'key':k,'content':ropts[j],'content_format':fmt if '$' in ropts[j] else 'plain'} for j,k in enumerate('ABCD')],'explanation':exp,'explanation_format':'markdown_math' if '$' in exp else 'plain','error_tags':[tag]})
 # weights currently 12 first, 6 next, 2 last; answers counts may not each 5 due rotation pattern
 sets.append({'subject_id':subject,'topic_id':topic,'title':f'数学1·一元函数积分学·第{s+1}套','questions':q})
with open('/Users/mac/Documents/integral_sets.json','w',encoding='utf-8') as f: json.dump(sets,f,ensure_ascii=False,indent=2)
