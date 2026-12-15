import { Layout } from "./components/Layout";
import { findRoute } from "./routes";

/** The whole page for ``path``. Navigation between pages is ordinary links (each page is its own
 * prerendered HTML file); the cart and orders survive it through the store's localStorage. */
export function App({ path }: { path: string }) {
  const route = findRoute(path);
  return (
    <Layout path={route.path}>
      <route.Page />
    </Layout>
  );
}
