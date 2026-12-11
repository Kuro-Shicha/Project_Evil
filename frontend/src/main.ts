import { createPinia } from 'pinia'
import { createApp } from 'vue'
import App from './App.vue'
import '@fontsource/fusion-pixel-12px-monospaced-sc'
import '@fontsource/fusion-pixel-12px-proportional-sc'
import './style.css'

const app = createApp(App)
app.use(createPinia())
app.mount('#app')
