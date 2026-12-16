import { createRoot } from "react-dom/client";
import { Auth } from "./Auth";
import "./style.css";

const root = document.getElementById("root");
if (root) createRoot(root).render(<Auth />);
