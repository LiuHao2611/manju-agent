# 读取文件
with open('src/components/QQTaskCenter.vue', 'r', encoding='utf-8') as f:
    content = f.read()

# 修复负面提示词的v-if条件
old_code = '''            <div class="tc-kv" v-if="selected.negative_prompt">
              <span class="tc-k">负面提示词</span><span class="tc-v">{{ selected.negativePrompt || selected.negative_prompt }}</span>
            </div>'''

new_code = '''            <div class="tc-kv" v-if="selected.negativePrompt || selected.negative_prompt">
              <span class="tc-k">负面提示词</span><span class="tc-v">{{ selected.negativePrompt || selected.negative_prompt }}</span>
            </div>'''

content = content.replace(old_code, new_code)

# 保存文件
with open('src/components/QQTaskCenter.vue', 'w', encoding='utf-8') as f:
    f.write(content)

print('负面提示词v-if条件已修复')
