import { createRoot } from "react-dom/client";
import { App } from "./App";
import { t } from "./texts";

document.documentElement.lang = t.language;

createRoot(document.body).render(<App />);
