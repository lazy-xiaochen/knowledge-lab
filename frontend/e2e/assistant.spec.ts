import { randomBytes } from 'node:crypto'
import { expect, test } from '@playwright/test'

test('indexes a real document, follows evidence and manages a chat on desktop and mobile', async ({ page }) => {
  const headers = { 'X-KL-Request': '1' }
  const user = await page.request.post('/api/auth/register', { headers, data: {
    username: 'rag_' + randomBytes(5).toString('hex'), display_name: '问答验收', password: randomBytes(24).toString('hex'),
  } })
  expect(user.status()).toBe(201)
  const doc = await page.request.post('/api/documents', { headers, data: {
    title: '课程安排', body: '## 软件工程\n\n软件工程课程的答辩地点在明理楼 312 室。',
  } })
  expect(doc.status()).toBe(201)
  await page.goto('/documents/' + (await doc.json()).id)
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  await button('智能索引').click()
  await button('加入智能知识库').click()
  await expect(page.getByRole('dialog')).toContainText('已索引', { timeout: 20000 })
  await button('关闭').click()
  await button('智能问答').click()
  await page.getByLabel('提问', { exact: true }).fill('软件工程课程答辩地点在哪里？')
  await button('发送').click()
  await expect(button('重新生成')).toBeVisible({ timeout: 20000 })
  await expect(page.locator('.ai-turn')).toContainText('312')
  await button('[1]').first().click()
  await expect(page.getByRole('dialog')).toContainText('明理楼 312 室')
  await button('关闭').click()
  await button('重命名会话').click()
  await page.getByLabel('会话名称').fill('答辩资料')
  await button('保存名称').click()
  await expect(page.getByRole('heading', { name: '答辩资料' })).toBeVisible()
  if (process.env.KL_AI_SHOTS) await page.screenshot({ path: process.env.KL_AI_SHOTS + '/desktop.png' })
  await page.setViewportSize({ width: 375, height: 720 })
  await button('重新生成').click()
  await expect(button('重新生成')).toBeEnabled()
  await expect(page.locator('.ai-turn')).toHaveCount(1)
  await expect(page.locator('.ai-turn')).toContainText('312')
  if (process.env.KL_AI_SHOTS) await page.screenshot({ path: process.env.KL_AI_SHOTS + '/mobile.png' })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375)
  await button('对话历史').click()
  await button('新建会话').click()
  await expect(page.getByText('从你的资料中查找答案')).toBeVisible()
  await button('对话历史').click()
  await button('答辩资料').click()
  await expect(page.locator('.ai-turn')).toContainText('312')
  page.once('dialog', dialog => dialog.accept())
  await button('删除会话').click()
  await expect(page.locator('.ai-turn')).toHaveCount(0)
})
