### Q1 · w1 · 答案 A
题干：设 $f(x)=\ln x$，$g(x)=x+1$，则复合函数 $f\bigl(g(x)\bigr)$ 的定义域为：
- A. $(-1,+\infty)$
- B. $(0,+\infty)$
- C. $(-\infty,+\infty)$
- D. $(-1,0)\cup(0,+\infty)$
解析：$f(g(x))=\ln(x+1)$，须 $x+1>0$ 即 $x>-1$，定义域 $(-1,+\infty)$。易错：把内层 $\ln$ 对 $x>0$ 的要求误当自变量约束，错选 B。
error_tags：复合函数定义域

### Q2 · w1 · 答案 B
题干：设 $f(x)=\sqrt{x}$，$g(x)=x-2$，则复合函数 $f\bigl(g(x)\bigr)$ 的定义域为：
- A. $(2,+\infty)$
- B. $[2,+\infty)$
- C. $[0,+\infty)$
- D. $(0,+\infty)$
解析：$f(g(x))=\sqrt{x-2}$，须 $x-2\ge0$ 即 $x\ge2$，定义域 $[2,+\infty)$。易错：漏等号取开区间错选 A，或误按 $f$ 定义域 $[0,+\infty)$ 错选 C。
error_tags：复合函数定义域

### Q3 · w1 · 答案 C
题干：设 $f(x)=\sqrt{x}$，$g(x)=x^2-1$，则复合函数 $f\bigl(g(x)\bigr)$ 的定义域为：
- A. $(-\infty,-1)\cup(1,+\infty)$
- B. $[-1,1]$
- C. $(-\infty,-1]\cup[1,+\infty)$
- D. $[1,+\infty)$
解析：$f(g(x))=\sqrt{x^2-1}$，须 $x^2-1\ge0$，即 $x\le-1$ 或 $x\ge1$，定义域 $(-\infty,-1]\cup[1,+\infty)$。易错：漏根号下可取零而用开区间错选 A，或只取右支错选 D。
error_tags：复合函数定义域

### Q4 · w1 · 答案 D
题干：设函数 $f(x)=\dfrac{x^3-1}{x-1}$ 在它的定义域内与下列哪个函数恒等：
- A. $x^2+x$
- B. $x^3-1$
- C. $x^2-1$
- D. $x^2+x+1$
解析：$\dfrac{x^3-1}{x-1}=x^2+x+1$（$x\ne1$），故定义域内恒等于 $x^2+x+1$。易错：错算成 $x^2+x$（A），或把 $x^3-1$ 本身当结果（B）。
error_tags：恒等化简，定义域

### Q5 · w1 · 答案 A
题干：数列 $a_n=\dfrac{3n^2+(-1)^n n}{n^2+1}$，则 $\displaystyle\lim_{n\to\infty}a_n$ 等于：
- A. $3$
- B. $1$
- C. $4$
- D. $0$
解析：$a_n=\dfrac{3n^2}{n^2+1}+\dfrac{(-1)^n n}{n^2+1}$，第一项 $\to3$，第二项绝对值 $\le\dfrac{n}{n^2+1}\to0$，故极限为 $3$。易错：把 $(-1)^n n$ 误判为无界而以为发散。
error_tags：数列极限

### Q6 · w1 · 答案 B
题干：已知数列 $\{a_n\}$ 收敛，则下列结论正确的是：
- A. $\{a_n\}$ 一定有极值
- B. $\{a_n\}$ 一定有界
- C. $\{a_n\}$ 一定单调
- D. $\{a_n\}$ 一定为正项数列
解析：收敛数列必有界。反例：$(−1)^n/n$ 收敛于 0 但不单调，排除 C。易错：把“有界不一定收敛”的反向关系记反。
error_tags：数列极限性质

### Q7 · w1 · 答案 C
题干：下列关于极限四则运算法则使用前提的说法正确的是：
- A. 只要 $\displaystyle\lim_{x\to a}f(x)$ 与 $\displaystyle\lim_{x\to a}g(x)$ 各自存在，$\displaystyle\lim(f+g)=\lim f+\lim g$ 就无条件成立
- B. 分子分母同趋于无穷大时，商的极限一定等于 $0$
- C. $\displaystyle\lim_{x\to a}\frac{f(x)}{g(x)}=\dfrac{\lim f}{\lim g}$ 成立，需 $\displaystyle\lim_{x\to a}g(x)\ne0$ 且两极限均存在
- D. 加法法则只要求 $\displaystyle\lim f+\lim g$ 存在，不要求二者分别存在
解析：商的极限法则要求分母极限非零且分子分母极限分别存在，选 C。易错：误把 $\infty/\infty$ 当可直接确定（B 片面）、或误以为只需和存在（D）。
error_tags：极限四则运算法则前提

### Q8 · w1 · 答案 D
题干：设 $f(x)=\begin{cases}\dfrac{x^2-4}{x-2},&x\ne2\\[2pt] 4,&x=2\end{cases}$，则 $x=2$ 是 $f$ 的：
- A. 可去间断点
- B. 跳跃间断点
- C. 无穷间断点
- D. 连续点
解析：$\displaystyle\lim_{x\to2}\frac{x^2-4}{x-2}=4$，且 $f(2)=4$，故在 $x=2$ 连续。易错：只算极限 $=4$ 未核对函数值已补为 4，误判可去间断点。
error_tags：分段函数连续

### Q9 · w1 · 答案 A
题干：设 $f(x)=\begin{cases}2x+1,&x<0\\[2pt] x^2,&x\ge0\end{cases}$，则 $\displaystyle\lim_{x\to0^-}f(x)$ 等于：
- A. $1$
- B. $0$
- C. $2$
- D. $\dfrac12$
解析：左极限取 $x<0$ 一段：$\displaystyle\lim_{x\to0^-}f(x)=\lim_{x\to0^-}(2x+1)=1$。易错：误取右极限 $x^2\to0$（B）或左段代端点得 $2$（C）。
error_tags：左右极限

### Q10 · w1 · 答案 B
题干：设 $f(x)=\dfrac{x^3-8}{x-2}$，$g(x)=\begin{cases}x^2+2x+4,&x\ne2\\[2pt]12,&x=2\end{cases}$，则下列说法正确的是：
- A. $f$ 与 $g$ 在 $x=2$ 处均连续
- B. $f$ 在 $x=2$ 处有可去间断点，$g$ 在 $x=2$ 处连续
- C. $f$ 在 $x=2$ 处连续，$g$ 在 $x=2$ 处有可去间断点
- D. $f$ 与 $g$ 在 $x=2$ 处均有可去间断点
解析：$f$ 在 $x=2$ 无定义，属可去间断点；$\displaystyle\lim_{x\to2}g(x)=\lim_{x\to2}(x^2+2x+4)=12=g(2)$，故 $g$ 连续。选 B。易错：漏判 $g$ 已显式补值，误以为 $g$ 也为可去间断点。
error_tags：可去间断点，分段函数连续

### Q11 · w1 · 答案 C
题干：设 $f(x)=\begin{cases}2,&x\le0\\[2pt] x+1,&x>0\end{cases}$，则 $x=0$ 处 $f$ 的间断点类型是：
- A. 可去间断点
- B. 连续点
- C. 跳跃间断点
- D. 无穷间断点
解析：$\displaystyle\lim_{x\to0^-}f(x)=2$，$\displaystyle\lim_{x\to0^+}f(x)=1$，$f(0)=2$。左右极限存在但不相等，故为跳跃间断点（若只改右支，左右仍不相等）。选 C。易错：误判为可去（左右极限不相等不能可去）。
error_tags：跳跃间断点

### Q12 · w1 · 答案 D
题干：设 $f(x)=\begin{cases}\dfrac{\sin 2x}{x},&x\ne0\\[2pt] 1,&x=0\end{cases}$，则 $x=0$ 是 $f$ 的：
- A. 连续点
- B. 跳跃间断点
- C. 无穷间断点
- D. 可去间断点
解析：$\displaystyle\lim_{x\to0}\frac{\sin 2x}{x}=2$，而 $f(0)=1$，两者不等，故为可去间断点，改 $f(0)=2$ 即可连续。易错：误按 $\sin x/x\to1$ 漏乘 2，误判连续。
error_tags：可去间断点，重要极限

### Q13 · w2 · 答案 A
题干：当 $x\to0$ 时，下列无穷小中阶数最高的是：
- A. $1-\cos x$
- B. $\tan x$
- C. $\ln(1+x)$
- D. $\sqrt{1+x}-1$
解析：$1-\cos x\sim\dfrac{x^2}{2}$（二阶），其余均为 $x$ 的一次（$\tan x\sim x$、$\ln(1+x)\sim x$、$\sqrt{1+x}-1\sim\dfrac x2$）。故最高阶为 $1-\cos x$，选 A。
error_tags：无穷小阶

### Q14 · w2 · 答案 B
题干：设 $f(x)=\begin{cases}\dfrac{\tan 2x}{x},&x\ne0\\[2pt] k,&x=0\end{cases}$ 在 $x=0$ 处连续，则 $k$ 等于：
- A. $1$
- B. $2$
- C. $4$
- D. $0$
解析：$\displaystyle\lim_{x\to0}\frac{\tan 2x}{x}=\lim_{x\to0}\frac{2x}{x}=2$，连续则 $k=2$。易错：误按 $\tan x\sim x$ 漏系数记成 $1$（A）。
error_tags：分段函数连续，等价无穷小

### Q15 · w2 · 答案 C
题干：设函数 $f$ 在闭区间 $[0,4]$ 上连续，且 $f(0)=2$，$f(4)=-1$，则下列结论一定正确的是：
- A. 方程 $f(x)=0$ 在 $(0,4)$ 内无实根
- B. $f$ 在 $[0,4]$ 上单调递减
- C. 方程 $f(x)=0$ 在 $(0,4)$ 内至少有一个实根
- D. $f$ 在 $[0,4]$ 上的最小值为 $-1$
解析：由零点定理，$f(0)f(4)=2×(-1)<0$，故 $(0,4)$ 内至少存在 $\xi$ 使 $f(\xi)=0$。易错：误把连续+端点异号与单调性、最值混为一谈。
error_tags：零点定理，闭区间上连续函数性质

### Q16 · w2 · 答案 A
题干：设函数 $f$ 在闭区间 $[a,b]$ 上连续，且 $f(a)$ 与 $f(b)$ 同号，则下列结论正确的是：
- A. 不能据此断定 $f$ 在 $(a,b)$ 内有无零点
- B. 由零点定理，$f$ 在 $(a,b)$ 内必无零点
- C. 由零点定理，$f$ 在 $(a,b)$ 内必有零点
- D. $f$ 在 $[a,b]$ 内必无最值
解析：零点定理条件须两端点异号；同号时定理不适用，故不能由同号否定或确定零点。A 正确。易错：误以为同号即无零点（B）、或反向扩大定理结论。
error_tags：零点定理使用条件

### Q17 · w2 · 答案 B
题干：设函数 $f(x)$ 在 $[0,1]$ 上连续，$f(0)=0$，$f(1)=1$，则方程 $f(x)=\dfrac12$ 在 $(0,1)$ 内：
- A. 一定无解
- B. 至少有一个实根
- C. 至多有一个实根
- D. 恰好有两个实根
解析：令 $g(x)=f(x)-\dfrac12$，$g$ 连续，$g(0)=-\dfrac12<0$，$g(1)=\dfrac12>0$，由零点定理 $g$ 在 $(0,1)$ 内有零点，故 $f(x)=\dfrac12$ 有实根。易错：误以为连续单调才有根，或把“有根”写成“唯一”。
error_tags：介值定理/零点定理

### Q18 · w2 · 答案 C
题干：设函数 $f(x)=\dfrac1x$，$g(x)=x$，则复合函数 $f\bigl(g(x)\bigr)$ 在 $x=0$ 处的间断点类型为：
- A. 可去间断点
- B. 连续点
- C. 无穷间断点
- D. 跳跃间断点
解析：$f(g(x))=\dfrac1x$，$x\to0^{\pm}$ 时 $\dfrac1x\to\pm\infty$，左右极限均不存在（趋于无穷），故为无穷间断点。易错：误判为跳跃（$\pm\infty$ 与有穷跳跃区分），或忽略 $x=0$ 无定义误判连续。
error_tags：无穷间断点，复合函数

### Q19 · w3 · 答案 D
题干：求极限 $\displaystyle\lim_{x\to\infty}x\left(e^{1/x}-1\right)$ 的值。
- A. $0$
- B. $e$
- C. $2$
- D. $1$
解析：令 $t=\dfrac1x$，则 $x\to\infty$ 时 $t\to0$，原极限 $=\displaystyle\lim_{t\to0}\frac{e^t-1}{t}=1$（重要极限）。易错：误把 $x$ 直接代入得 $\infty\cdot0$ 不确定而漏换元，或误记为 $e$（B）。
error_tags：重要极限换元

### Q20 · w3 · 答案 D
题干：求极限 $\displaystyle\lim_{x\to0}\frac{x^2-\sin^2 x}{x^4}$ 的值。
- A. $\dfrac12$
- B. $0$
- C. $-\dfrac13$
- D. $\dfrac13$
解析：麦克劳林展开 $\sin x=x-\dfrac{x^3}{6}+o(x^3)$，故 $\sin^2 x=x^2-\dfrac{x^4}{3}+o(x^4)$。代入分子：$x^2-(x^2-\dfrac{x^4}{3}+o(x^4))=\dfrac{x^4}{3}+o(x^4)$，故原极限 $=\dfrac13$。易错：误按 $\sin x\sim x$ 得到 $x^2-x^2=0$（B），或漏掉 $x^3$ 交叉项符号记反。
error_tags：泰勒展开，综合极限