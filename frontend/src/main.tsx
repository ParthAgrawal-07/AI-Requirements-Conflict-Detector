import React from "react";
import ReactDOM from "react-dom/client";
import App from "./app/App";
import { startFormMessages } from "./app/formMessages";
import { startTheme } from "./app/theme";
import "./styles/tokens.css";
import "./styles/components.css";
import "./styles/workspace.css";
import "./styles/screens.css";

startTheme();
startFormMessages();

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
