// Styles live inside the Shadow DOM so host-page CSS can't leak in (and ours can't leak out).
export const styles = `
:host { all: initial; }
* { box-sizing: border-box; font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
.root { position: fixed; bottom: 20px; z-index: 2147483000; --primary: #0B5FFF; }
.root.right { right: 20px; } .root.left { left: 20px; }
.launcher { width: 56px; height: 56px; border-radius: 50%; border: none; cursor: pointer;
  background: var(--primary); color: #fff; font-size: 24px; box-shadow: 0 4px 14px rgba(0,0,0,.25); }
.launcher:focus-visible, button:focus-visible, textarea:focus-visible, a:focus-visible {
  outline: 3px solid #111; outline-offset: 2px; }
.panel { position: absolute; bottom: 72px; width: min(380px, calc(100vw - 32px));
  height: min(560px, calc(100vh - 120px)); background: #fff; color: #111; border-radius: 14px;
  box-shadow: 0 10px 40px rgba(0,0,0,.25); display: flex; flex-direction: column; overflow: hidden; }
.root.right .panel { right: 0; } .root.left .panel { left: 0; }
.header { background: var(--primary); color: #fff; padding: 12px 14px; display: flex;
  justify-content: space-between; align-items: center; font-weight: 600; }
.header button { background: transparent; border: none; color: #fff; font-size: 20px; cursor: pointer; }
.log { flex: 1; overflow-y: auto; padding: 12px; display: flex; flex-direction: column; gap: 10px; }
.msg { max-width: 85%; padding: 9px 12px; border-radius: 12px; line-height: 1.45; font-size: 14px;
  white-space: pre-wrap; word-wrap: break-word; }
.msg.user { align-self: flex-end; background: var(--primary); color: #fff; }
.msg.bot { align-self: flex-start; background: #f1f3f5; color: #111; }
.msg a { color: inherit; text-decoration: underline; }
.cite { font-size: 11px; vertical-align: super; margin-left: 1px; }
.sources { margin-top: 6px; font-size: 12px; padding-left: 16px; }
.order { margin-top: 8px; background: #fff; border: 1px solid #dde1e6; border-radius: 10px;
  padding: 8px; white-space: normal; }
.order ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.order li { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.order .item { flex: 1; min-width: 0; }
.order .price { font-weight: 600; }
.order button { background: var(--primary); color: #fff; border: none; border-radius: 6px;
  padding: 4px 8px; cursor: pointer; font-size: 12px; }
.order .note { flex-basis: 100%; font-size: 12px; color: #a40000; }
.order .checkout { display: block; margin-top: 8px; text-align: center; background: var(--primary);
  color: #fff; border-radius: 8px; padding: 7px; font-weight: 600; text-decoration: none; }
.order .checkout.quiet { background: #fff; color: var(--primary); border: 1px solid var(--primary); }
.status { font-size: 12px; color: #555; font-style: italic; }
.fb { margin-top: 4px; display: flex; gap: 6px; }
.fb button { background: none; border: 1px solid #ccc; border-radius: 6px; cursor: pointer; font-size: 12px; padding: 2px 6px; }
.fb button[aria-pressed="true"] { background: #e7ecff; border-color: var(--primary); }
form { display: flex; gap: 8px; padding: 10px; border-top: 1px solid #e5e7eb; }
textarea { flex: 1; resize: none; border: 1px solid #c4c8cf; border-radius: 8px; padding: 8px;
  font-size: 14px; height: 40px; color: #111; background: #fff; }
form button { background: var(--primary); color: #fff; border: none; border-radius: 8px;
  padding: 0 14px; cursor: pointer; font-weight: 600; }
form button:disabled { opacity: .5; cursor: default; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
@media (prefers-reduced-motion: no-preference) { .panel { animation: pop .15s ease-out; } }
@keyframes pop { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }
`;
