import { randomBytes } from 'node:crypto'
import { expect, test, type Page } from '@playwright/test'

const headers = { 'X-KL-Request': '1' }
const original = '从这里开始阅读，先观察查询计划。'
const title = '数据库学习笔记'

async function seed(page: Page, theme: 'light' | 'dark') {
  const profile = { display_name: '测试读者', theme, editor_layout: 'read', autosave_seconds: 0 }
  const registered = await page.request.post('/api/auth/register', { headers, data: {
    username: 'reader_' + randomBytes(6).toString('hex'), password: randomBytes(24).toString('hex'),
    display_name: profile.display_name,
  } })
  expect(registered.status()).toBe(201)
  expect((await page.request.put('/api/auth/me', { headers, data: profile })).ok()).toBeTruthy()
  const created = await page.request.post('/api/documents', { headers, data: { title, body: original } })
  expect(created.status()).toBe(201)
  return '/documents/' + (await created.json()).id
}

async function checkWidth(page: Page) {
  const overflow = await page.locator([
    'html', '.workspace', '.sidebar-scroll', '.document-list', '.document-items', '.detail-pane',
    '.editor-top', '.editor-toolbar', '.preview-pane', '.cm-scroller', '.modal', '.text-preview',
  ].join(',')).evaluateAll(nodes => nodes.filter(node => node.clientWidth && node.scrollWidth > node.clientWidth + 1)
    .map(node => node.className || node.tagName))
  expect(overflow).toEqual([])
}

test('mobile search, save, reload, compare history and open an existing file', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const path = await seed(page, 'light')
  const attachment = await page.request.post('/api' + path + '/attachments', {
    headers, multipart: { file: { name: '样本.txt', mimeType: 'text/plain', buffer: Buffer.from('原有附件内容') } },
  })
  expect(attachment.status()).toBe(201)
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  await page.goto('/')
  await button('打开导航').click()
  await expect(button('我的收藏')).toBeVisible()
  await checkWidth(page)
  await button('关闭导航').click()
  const search = page.getByRole('searchbox', { name: '搜索文档' })
  await search.fill('不存在的词')
  await expect(page.getByText('没有匹配的文档', { exact: true })).toBeVisible()
  await button('清空关键词').click()
  await expect(search).toBeFocused()
  await expect(page.locator('.document-row')).toHaveCount(1)
  await search.fill('查询计划')
  await expect(page.locator('.snippet mark')).toHaveText('查询计划')
  await checkWidth(page)
  await page.locator('.document-row').click()
  await expect(page.locator('.markdown')).toContainText(original)
  await button('打开导航').click()
  await page.keyboard.press('Escape')
  await expect(page.locator('.markdown')).toBeVisible()
  await button('编辑').click()
  const changed = '更新后的正文。' + 'PostgreSQL'.repeat(18)
  await page.locator('.cm-content').fill(changed)
  await expect(page.getByRole('status')).toContainText('未保存')
  await checkWidth(page)
  for (const name of ['阅读', '编辑', '预览', '历史版本', '保存', '附件']) {
    await expect(button(name)).toBeInViewport({ ratio: 1 })
    await button(name).click({ trial: true })
  }
  await button('保存').click()
  await expect(page.getByText(/r2 · 已同步/)).toBeVisible()
  await page.reload()
  await expect(page.locator('.markdown')).toHaveText(changed)
  await checkWidth(page)
  await button('历史版本').focus()
  await page.keyboard.press('Enter')
  const dialog = page.getByRole('dialog', { name: '文档历史' })
  await dialog.getByRole('button', { name: /^r1\b/ }).click()
  await expect(dialog.locator('pre')).toHaveText([original, changed])
  await expect(button('恢复为当前版本')).toBeInViewport({ ratio: 1 })
  await checkWidth(page)
  await page.keyboard.press('Escape')
  await expect(button('历史版本')).toBeFocused()
  await button('附件').click()
  await page.getByRole('button', { name: /^样本\.txt/ }).click()
  await expect(page.locator('.file-preview pre')).toHaveText('原有附件内容')
  await checkWidth(page)
})

test('a delayed save and a real revision conflict preserve the latest draft', async ({ page }) => {
  const path = await seed(page, 'dark')
  const url = '/api' + path
  await page.goto(path)
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await expect(page.locator('.markdown')).toHaveText(original)
  await page.keyboard.press('/')
  const search = page.getByRole('searchbox', { name: '搜索文档' })
  await expect(search).toBeFocused()
  await search.fill('查询计划')
  await search.press('Escape')
  await expect(search).toHaveValue('')
  await page.getByRole('button', { name: '编辑', exact: true }).click()
  const editor = page.locator('.cm-content')
  await editor.fill('已发送的正文')
  // Delay delivery of a real PATCH response until the user has undone that edit.
  let release!: () => void
  const resumed = new Promise<void>(resolve => { release = resolve })
  await page.route(url, async route => {
    const response = await route.fetch()
    await resumed
    await route.fulfill({ response })
  }, { times: 1 })
  await editor.press('Control+s')
  try {
    await expect(page.getByText(/正在保存/)).toBeVisible()
    await editor.fill(original)
  } finally {
    release()
  }
  await expect(page.getByText(/r2 · 未保存/)).toBeVisible()
  await expect(editor).toHaveText(original)
  const other = await page.request.patch(url, { headers, data: { body: '另一个窗口', expected_revision: 2 } })
  expect(other.status()).toBe(200)
  await editor.fill('冲突后保留的草稿')
  await editor.press('Control+s')
  await expect(page.getByRole('alert')).toContainText('文档已更新')
  await expect(editor).toHaveText('冲突后保留的草稿')
  await expect(page.getByRole('button', { name: '重试保存' })).toBeEnabled()
  await page.reload()
  await expect(page.locator('.markdown')).toHaveText('冲突后保留的草稿')
  const stored = await page.request.get(url)
  expect(stored.ok()).toBeTruthy()
  expect(await stored.json()).toMatchObject({ body: '另一个窗口', revision: 3 })
  const versions: { revision: number }[] = await (await page.request.get(url + '/versions')).json()
  expect(versions.map(version => version.revision)).toEqual([3, 2, 1])
})
