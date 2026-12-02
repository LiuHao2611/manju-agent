# 读取文件
with open('src/components/QQTaskCenter.vue', 'r', encoding='utf-8') as f:
    content = f.read()

# 去掉重复的提示词显示，保留原来的那个
old_code = '''            <div class="tc-kv" v-if="selected.prompt">
              <span class="tc-k">正面提示词</span><span class="tc-v">{{ selected.prompt }}</span>
            </div>
            <div class="tc-kv" v-if="selected.negativePrompt">
              <span class="tc-k">负面提示词</span><span class="tc-v">{{ selected.negativePrompt }}</span>
            </div>'''

# 先找到原来的提示词部分，把它改成正面提示词
old_prompt_section = '''            <div class="tc-kv" v-if="selected.prompt">
              <span class="tc-k">提示词</span><span class="tc-v">{{ selected.prompt }}</span>
            </div>'''

new_prompt_section = '''            <div class="tc-kv" v-if="selected.prompt">
              <span class="tc-k">正面提示词</span><span class="tc-v">{{ selected.prompt }}</span>
            </div>
            <div class="tc-kv" v-if="selected.negativePrompt">
              <span class="tc-k">负面提示词</span><span class="tc-v">{{ selected.negativePrompt }}</span>
            </div>'''

# 先去掉我加的重复部分
content = content.replace(old_code, '')

# 然后把原来的提示词部分改成正面提示词 + 负面提示词
content = content.replace(old_prompt_section, new_prompt_section)

# 保存文件
with open('src/components/QQTaskCenter.vue', 'w', encoding='utf-8') as f:
    f.write(content)

print('重复的提示词显示已去掉')
