import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import dayjs from 'dayjs'
import 'dayjs/locale/zh-cn'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import App from './App.vue'
import router from './router'
import './style.css'

// dayjs 设为中文：日期选择器 format 里的 ddd（星期）才会输出「周日」而非「Sun」
dayjs.locale('zh-cn')

const app = createApp(App)

for (const [key, comp] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, comp)
}

// 中文 locale：日期/分页等内置控件文案中文化（如日期选择器星期显示「周日」而非「Sun」）
app.use(ElementPlus, { locale: zhCn })
app.use(router)
app.mount('#app')
