import { defineTool } from '/Users/mac/Library/Application Support/DeepSeekHarness/dsh/node_modules/@deepseek-ai/dsh-tools/lib/index.js';
export const inject = ['shell', 'tools'];
export const name = 'dsh-service-manager-build';
export function apply(ctx) {
  const tool = defineTool({
    name: 'dsh_service_manager_build',
    description: '构建 DSH 服务管理器 Android debug APK；可选安装到一个或所有已授权设备。',
    parameters: {
      install: { type: 'boolean', description: '是否在构建后安装 APK。默认 false。' },
      device_serial: { type: 'string', description: '可选 Android 设备序列号；仅 install=true 时生效。' }
    },
    output: {
      schema: {
        type: 'object', additionalProperties: false,
        properties: {
          exitCode: { type: 'integer' }, signal: { oneOf: [{ type: 'string' }, { type: 'null' }] },
          timedOut: { type: 'boolean' }, aborted: { type: 'boolean' }, stdout: { type: 'string' }, stderr: { type: 'string' }
        }
      },
      render(_args, value) {
        const lines = [];
        if (value.stdout) lines.push(value.stdout);
        if (value.stderr) lines.push('[stderr]\n' + value.stderr);
        if (value.signal !== null) lines.push('[killed by signal: ' + value.signal + ']');
        else if (value.exitCode !== 0) lines.push('[exit code: ' + value.exitCode + ']');
        if (value.timedOut) lines.push('[timed out]');
        return [{ type: 'text', text: lines.join('\n') || '(no output)' }];
      }
    },
    async execute(args, exec) {
      const script = '/Users/mac/Documents/ai/Project/DSHUnifiedDaemon/DSHServiceManager/build-install-debug.sh';
      const quote = (value) => "'" + String(value).replaceAll("'", "'\\''") + "'";
      const parts = [quote(script)];
      if (args.install === true) {
        parts.push('--install');
        if (args.device_serial !== undefined) parts.push(quote(args.device_serial));
      }
      const result = await ctx.shell.run(ctx.shell.resolve({
        command: 'zsh ' + parts.join(' '),
        workdir: '/Users/mac/Documents/ai/Project/DSHUnifiedDaemon/DSHServiceManager',
        signal: exec.signal
      }));
      return { exitCode: result.exitCode, signal: result.signal, timedOut: result.timedOut, aborted: result.aborted, stdout: result.stdout.text, stderr: result.stderr.text };
    }
  });
  return ctx.tools.register(tool);
}
