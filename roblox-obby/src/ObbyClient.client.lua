-- Интерфейс обби: этап, таймер, подсказки и экран победы.

local Players = game:GetService("Players")
local ReplicatedStorage = game:GetService("ReplicatedStorage")
local RunService = game:GetService("RunService")

local player = Players.LocalPlayer
local remotes = ReplicatedStorage:WaitForChild("ObbyRemotes")
local notifyRemote = remotes:WaitForChild("Notify")
local restartRemote = remotes:WaitForChild("Restart")

local playerGui = player:WaitForChild("PlayerGui")

local gui = Instance.new("ScreenGui")
gui.Name = "ObbyHud"
gui.ResetOnSpawn = false
gui.IgnoreGuiInset = true
gui.Parent = playerGui

local function makeLabel(parent, name, size, position, textSize)
	local label = Instance.new("TextLabel")
	label.Name = name
	label.BackgroundTransparency = 1
	label.Size = size
	label.Position = position
	label.Font = Enum.Font.GothamBold
	label.TextSize = textSize
	label.TextColor3 = Color3.fromRGB(255, 255, 255)
	label.TextStrokeTransparency = 0.4
	label.TextXAlignment = Enum.TextXAlignment.Left
	label.Text = ""
	label.Parent = parent
	return label
end

local panel = Instance.new("Frame")
panel.Name = "Panel"
panel.Size = UDim2.fromOffset(280, 118)
panel.Position = UDim2.fromOffset(18, 18)
panel.BackgroundColor3 = Color3.fromRGB(18, 24, 38)
panel.BackgroundTransparency = 0.2
panel.BorderSizePixel = 0
panel.Parent = gui

local corner = Instance.new("UICorner")
corner.CornerRadius = UDim.new(0, 12)
corner.Parent = panel

local title = makeLabel(panel, "Title", UDim2.new(1, -24, 0, 28), UDim2.fromOffset(12, 8), 20)
title.Text = "Небесный обби"

local stageLabel = makeLabel(panel, "Stage", UDim2.new(1, -24, 0, 24), UDim2.fromOffset(12, 40), 18)
local timeLabel = makeLabel(panel, "Time", UDim2.new(1, -24, 0, 24), UDim2.fromOffset(12, 66), 18)

local hint = makeLabel(gui, "Hint", UDim2.new(1, -40, 0, 28), UDim2.new(0, 20, 1, -48), 16)
hint.TextXAlignment = Enum.TextXAlignment.Center
hint.Text = "WASD — бег, Пробел — прыжок. Красное убивает, синие площадки сохраняют этап."

local toast = makeLabel(gui, "Toast", UDim2.new(1, -40, 0, 32), UDim2.new(0, 20, 0, 150), 22)
toast.TextXAlignment = Enum.TextXAlignment.Center
toast.TextTransparency = 1
toast.TextStrokeTransparency = 1

local winFrame = Instance.new("Frame")
winFrame.Name = "Win"
winFrame.AnchorPoint = Vector2.new(0.5, 0.5)
winFrame.Position = UDim2.fromScale(0.5, 0.5)
winFrame.Size = UDim2.fromOffset(360, 210)
winFrame.BackgroundColor3 = Color3.fromRGB(18, 24, 38)
winFrame.Visible = false
winFrame.Parent = gui

local winCorner = Instance.new("UICorner")
winCorner.CornerRadius = UDim.new(0, 16)
winCorner.Parent = winFrame

local winTitle = makeLabel(winFrame, "WinTitle", UDim2.new(1, -32, 0, 40), UDim2.fromOffset(16, 18), 28)
winTitle.TextXAlignment = Enum.TextXAlignment.Center
winTitle.Text = "Финиш!"

local winTime = makeLabel(winFrame, "WinTime", UDim2.new(1, -32, 0, 32), UDim2.fromOffset(16, 68), 20)
winTime.TextXAlignment = Enum.TextXAlignment.Center

local restartButton = Instance.new("TextButton")
restartButton.Name = "Restart"
restartButton.AnchorPoint = Vector2.new(0.5, 1)
restartButton.Position = UDim2.new(0.5, 0, 1, -20)
restartButton.Size = UDim2.fromOffset(200, 44)
restartButton.BackgroundColor3 = Color3.fromRGB(80, 170, 255)
restartButton.Font = Enum.Font.GothamBold
restartButton.TextSize = 20
restartButton.TextColor3 = Color3.fromRGB(255, 255, 255)
restartButton.Text = "Ещё раз"
restartButton.Parent = winFrame

local buttonCorner = Instance.new("UICorner")
buttonCorner.CornerRadius = UDim.new(0, 10)
buttonCorner.Parent = restartButton

local stats = player:WaitForChild("leaderstats")
local stageValue = stats:WaitForChild("Stage")

local toastToken = 0
local function showToast(text)
	toastToken += 1
	local token = toastToken
	toast.Text = text
	toast.TextTransparency = 0
	toast.TextStrokeTransparency = 0.4
	task.delay(2.2, function()
		if toastToken == token then
			toast.TextTransparency = 1
			toast.TextStrokeTransparency = 1
		end
	end)
end

notifyRemote.OnClientEvent:Connect(function(kind, value)
	if kind == "checkpoint" then
		showToast("Чекпоинт " .. tostring(value))
	elseif kind == "need_checkpoints" then
		showToast("Сначала пройдите все чекпоинты")
	elseif kind == "win" then
		winFrame.Visible = true
		winTime.Text = "Время: " .. string.format("%.1f", value) .. " с"
	end
end)

restartButton.MouseButton1Click:Connect(function()
	winFrame.Visible = false
	restartRemote:FireServer()
end)

RunService.RenderStepped:Connect(function()
	stageLabel.Text = "Этап: " .. tostring(stageValue.Value)
	if player:GetAttribute("Won") then
		local finishTime = player:GetAttribute("FinishTime") or 0
		timeLabel.Text = "Время: " .. string.format("%.1f", finishTime) .. " с"
	else
		local started = player:GetAttribute("RunStarted")
		if started then
			timeLabel.Text = "Время: " .. string.format("%.1f", workspace:GetServerTimeNow() - started) .. " с"
		else
			timeLabel.Text = "Время: 0.0 с"
		end
	end
end)
