import { randomBytes } from 'node:crypto'
import { mkdir } from 'node:fs/promises'
import { join } from 'node:path'
import { expect, test } from '@playwright/test'

const note = [
  '# 索引与查询计划',
  '',
  '这篇笔记记录如何判断 PostgreSQL 是否有效利用索引。',
  '',
  '## 先观察，再调整',
  '',
  '> 观察扫描行数与结果集大小，再判断索引是否值得创建。',
  '',
  '| 观察项 | 检查方法 |',
  '| --- | --- |',
  '| 扫描类型 | 对比全表扫描与索引扫描 |',
  '| 行数估算 | 对比计划行数和实际行数 |',
  '',
  '复合索引适合能同时缩小多个条件范围的查询。索引维护成本也应计入评估。',
  '',
  '$$',
  'T_{total} = T_{scan} + T_{filter}',
  '$$',
  '',
  '~~~sql',
  'EXPLAIN (ANALYZE, BUFFERS)',
  'SELECT title FROM notes WHERE category = 2;',
  '~~~',
].join('\n')

test('registers, saves real Markdown, searches, opens graph and works on mobile', async ({ page }) => {
  const username = 'browser_' + randomBytes(5).toString('hex')
  const password = randomBytes(24).toString('base64url')
  await page.goto('/')
  await page.getByRole('button', { name: '还没有账户？注册' }).click()
  await page.getByLabel('用户名').fill(username)
  await page.getByLabel('显示名称').fill('演示工作区')
  await page.getByLabel('密码', { exact: true }).fill(password)
  await page.getByRole('button', { name: '注册', exact: true }).click()
  await expect(page.getByRole('button', { name: '账户设置' })).toBeVisible()

  async function seed(path: string, data: object) {
    const response = await page.request.post('/api' + path, {
      data, headers: { 'X-KL-Request': '1' },
    })
    expect(response.ok(), await response.text()).toBeTruthy()
    return response.json()
  }
  const folder = await seed('/folders', { name: '技术笔记' })
  await seed('/folders', { name: '数据库', parent_id: folder.id })
  await seed('/folders', { name: '阅读记录' })
  const tag = await seed('/tags', { name: '数据库' })
  await seed('/tags', { name: '后端' })
  await seed('/tags', { name: '待读' })
  const related = await seed('/documents', { title: '事务隔离级别', body: '区分读已提交、可重复读和串行化。', folder_id: folder.id, tag_ids: [tag.id] })
  await seed('/documents', { title: '部署前的备份演练', body: '在独立数据库里验证恢复，再决定何时切换。' })
  await seed('/documents', { title: '本周阅读清单', body: '接下来读数据库索引与查询优化。' })
  await page.reload()

  await page.getByRole('complementary', { name: '知识库导航' }).getByRole('button', { name: '新建文档' }).click()
  const create = page.getByRole('dialog', { name: '新建文档' })
  await create.getByLabel('文档标题').fill('索引与查询计划')
  await create.getByRole('button', { name: '创建文档' }).click()
  await expect(page.getByLabel('文档标题')).toHaveValue('索引与查询计划')
  await page.locator('.cm-content').fill(note + '\n\n[事务隔离级别](/documents/' + related.id + ')\n')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByText(/r2 · 已同步/)).toBeVisible()
  await expect(page.locator('.preview-pane .katex')).toBeVisible()
  await expect(page.locator('.preview-pane table')).toBeVisible()

  await page.getByRole('button', { name: '整理分类' }).click()
  const classify = page.getByRole('dialog', { name: '整理文档' })
  await classify.getByLabel('目录').selectOption(folder.id)
  await classify.getByLabel('数据库', { exact: true }).check()
  await classify.getByRole('button', { name: '保存分类' }).click()
  await expect(page.getByText(/r3 · 已同步/)).toBeVisible()
  await page.getByRole('button', { name: '收藏', exact: true }).click()
  await expect(page.getByRole('button', { name: '取消收藏', exact: true })).toBeVisible()

  const search = page.getByRole('searchbox', { name: '搜索文档' })
  await search.fill('查询计划')
  await expect(page.locator('.document-items mark').first()).toHaveText('查询计划')
  await page.getByRole('button', { name: '清除搜索' }).click()
  await expect(page.locator('.document-list .list-heading span')).toHaveText('4 篇')

  const screens = process.env.KL_SCREENSHOTS_DIR
  if (screens) {
    await mkdir(screens, { recursive: true })
    await expect(page.locator('.toast')).toBeHidden()
    await page.locator('.cm-scroller').evaluate(surface => { surface.scrollTop = 0 })
    await page.screenshot({ path: join(screens, 'workbench.png'), animations: 'disabled' })
  }

  await page.getByRole('button', { name: '关系图谱' }).click()
  await expect(page.getByRole('heading', { name: '关系图谱' })).toBeVisible()
  await page.getByRole('link', { name: '打开 事务隔离级别' }).click()
  await expect(page.getByLabel('文档标题')).toHaveValue('事务隔离级别')
  await page.getByRole('button', { name: '知识统计' }).click()
  await expect(page.getByRole('heading', { name: '编辑活跃度' })).toBeVisible()

  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: '返回文档列表' }).click()
  await expect(page.getByRole('complementary', { name: '知识库导航' })).toBeHidden()
  await page.getByRole('button', { name: /索引与查询计划/ }).click()
  await expect(page.getByLabel('文档标题')).toHaveValue('索引与查询计划')
  await page.getByRole('button', { name: '阅读', exact: true }).click()
  await expect(page.locator('.preview-pane h1')).toHaveText('索引与查询计划')
  if (screens) await page.screenshot({ path: join(screens, 'mobile.png'), animations: 'disabled' })
  await page.reload()
  await expect(page.getByLabel('文档标题')).toHaveValue('索引与查询计划')
  await expect(page.locator('.preview-pane .katex')).toBeVisible()
})
