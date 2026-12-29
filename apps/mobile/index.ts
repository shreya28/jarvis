import { registerRootComponent } from "expo";

// Background task definitions must be registered when the JS bundle loads, before any UI.
import "./src/lib/background";
import App from "./App";

registerRootComponent(App);
