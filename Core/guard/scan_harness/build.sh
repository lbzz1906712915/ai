#!/bin/zsh
# 编译扫描王 harness，产出两个 dex 到 assets/runtime/camscanner/。
#
# 为什么是两个：
#   launcher.dex  只含 boot.Launcher，挂在 CLASSPATH 上（system loader）。
#                  app_process 的入口类必须能被 system loader 找到。
#   helper.dex    含 boot.CsBoot/CsRun/CsPipeline/CsContext/NativeLibs + com.m 空壳，
#                 只出现在 DexClassLoader 的 classpath 上。
#
# 为什么不能合成一个：System.load 加载的 so 会挂到「调用它的那个 loader」上。
# 如果库由 system loader 加载，而 ScannerEngine 来自 DexClassLoader，JNI 查找
# 会报 UnsatisfiedLinkError: No implementation found ... is the library loaded?
# 所以 NativeLibs 必须与扫描王的类在同一个 DexClassLoader 里执行。
set -eu
HERE=${0:a:h}
ROOT=${HERE:h:h:h}
SDK=$ROOT/assets/runtime/android-sdk/16111833
BT=$SDK/build-tools/36.0.0
JDK=$ROOT/assets/runtime/jdk/temurin-17.0.21.1+2/Contents/Home
AJAR=$SDK/platforms/android-34/android.jar
OUT=$ROOT/assets/runtime/camscanner
SRC=$HERE/src

[ -x "$JDK/bin/javac" ] || { echo "缺 JDK: $JDK" >&2; exit 1; }
[ -f "$AJAR" ] || { echo "缺 android.jar: $AJAR" >&2; exit 1; }
[ -x "$BT/d8" ] || { echo "缺 d8: $BT/d8" >&2; exit 1; }

export JAVA_HOME=$JDK PATH=$JDK/bin:$PATH
B=$(mktemp -d)
trap 'rm -rf "$B"' EXIT
mkdir -p "$B/launcher" "$B/helper" "$B/lout" "$B/hout" "$OUT"

# -source 8：d8 的 min-api 23 要 Java 8 字节码；lambda 在 -source 8 下不可用，只能写匿名类。
javac -encoding UTF-8 -nowarn -source 8 -target 8 -bootclasspath "$AJAR" \
  -d "$B/launcher" "$SRC/boot/Launcher.java"
javac -encoding UTF-8 -nowarn -source 8 -target 8 -bootclasspath "$AJAR" -d "$B/helper" \
  "$SRC/boot/CsBoot.java" "$SRC/boot/NativeLibs.java" "$SRC/boot/CsRun.java" \
  "$SRC/boot/CsPipeline.java" "$SRC/boot/CsContext.java" "$SRC/boot/FsContext.java" \
  "$SRC/boot/MemPrefs.java" "$SRC/boot/QualityProbe.java" "$SRC/boot/MethodDump.java" "$SRC/boot/SetterDump.java" \
  "$SRC/boot/SizeProbe.java" "$SRC/boot/PreferenceProbe.java" "$SRC/boot/PrefPairProbe.java" \
  "$SRC/com/m.java"

# d8 的输出目录必须预先存在
"$BT/d8" --min-api 23 --lib "$AJAR" --output "$B/lout" $(find "$B/launcher" -name '*.class') >/dev/null
"$BT/d8" --min-api 23 --lib "$AJAR" --output "$B/hout" $(find "$B/helper" -name '*.class') >/dev/null

cp "$B/lout/classes.dex" "$OUT/launcher.dex"
cp "$B/hout/classes.dex" "$OUT/helper.dex"
echo "launcher.dex $(stat -f%z "$OUT/launcher.dex") B"
echo "helper.dex   $(stat -f%z "$OUT/helper.dex") B"

# 旧路径还在：harness.dex 是「自己串 JNI」那版（Main.java），端口层已切到
# Launcher+helper 这条，保留构建是为了对照实验不失效。
javac -encoding UTF-8 -nowarn -source 8 -target 8 -bootclasspath "$AJAR" \
  -d "$B/lout" $(find "$SRC" -name 'Main.java') \
  "$SRC/com/intsig/scanner/ScannerEngine.java" "$SRC/com/intsig/nativelib/PageScanner.java" 2>/dev/null \
  && "$BT/d8" --min-api 23 --lib "$AJAR" --output "$B/lout" \
       $(find "$B/lout" -name '*.class') >/dev/null \
  && cp "$B/lout/classes.dex" "$OUT/harness.dex" \
  && echo "harness.dex  $(stat -f%z "$OUT/harness.dex") B" \
  || echo "harness.dex 跳过（旧版对照用，失败不影响主链路）"
