-- Серверная логика обби: чекпоинты, опасности, движущиеся платформы и финиш.

local Players = game:GetService("Players")
local RunService = game:GetService("RunService")
local ReplicatedStorage = game:GetService("ReplicatedStorage")

local map = workspace:WaitForChild("SkyObby")
local checkpointsFolder = map:WaitForChild("Checkpoints")
local hazardsFolder = map:WaitForChild("Hazards")
local moversFolder = map:WaitForChild("Movers")
local fadersFolder = map:WaitForChild("Faders")
local spinnersFolder = map:WaitForChild("Spinners")
local finishPad = map:WaitForChild("Finish")

local remotes = ReplicatedStorage:WaitForChild("ObbyRemotes")
local notifyRemote = remotes:WaitForChild("Notify")
local restartRemote = remotes:WaitForChild("Restart")

local checkpoints = {}
for _, inst in ipairs(checkpointsFolder:GetChildren()) do
	if inst:IsA("SpawnLocation") then
		local stageValue = inst:FindFirstChild("Stage")
		if stageValue then
			checkpoints[stageValue.Value] = inst
		end
	end
end

local lastStage = 0
for stage in pairs(checkpoints) do
	if stage > lastStage then
		lastStage = stage
	end
end

Players.CharacterAutoLoads = false

local dying = {}
local finished = {}

local function getLeaderstats(player)
	return player:FindFirstChild("leaderstats")
end

local function getStage(player)
	local stats = getLeaderstats(player)
	local stage = stats and stats:FindFirstChild("Stage")
	return stage and stage.Value or 0
end

local function setStage(player, stage)
	local stats = getLeaderstats(player)
	local stageValue = stats and stats:FindFirstChild("Stage")
	if stageValue then
		stageValue.Value = stage
	end
end

local function checkpointFor(player)
	return checkpoints[getStage(player)] or checkpoints[0]
end

local function paintCheckpoint(part, reached)
	if reached then
		part.Color = Color3.fromRGB(80, 220, 120)
	else
		part.Color = Color3.fromRGB(70, 160, 255)
	end
end

local function refreshCheckpoints(player)
	local stage = getStage(player)
	for index, part in pairs(checkpoints) do
		paintCheckpoint(part, index <= stage)
	end
end

local function teleportToCheckpoint(player)
	local character = player.Character
	local root = character and character:FindFirstChild("HumanoidRootPart")
	local pad = checkpointFor(player)
	if root and pad then
		character:PivotTo(pad.CFrame + Vector3.new(0, 4, 0))
	end
end

local function killPlayer(player)
	if dying[player] or finished[player] then
		return
	end
	local character = player.Character
	local humanoid = character and character:FindFirstChildOfClass("Humanoid")
	if not humanoid or humanoid.Health <= 0 then
		return
	end
	dying[player] = true
	humanoid.Health = 0
end

local function playerFromHit(hit)
	local character = hit and hit.Parent
	if not character then
		return nil
	end
	local humanoid = character:FindFirstChildOfClass("Humanoid")
	if not humanoid then
		return nil
	end
	return Players:GetPlayerFromCharacter(character)
end

local function setupLeaderstats(player)
	local stats = Instance.new("Folder")
	stats.Name = "leaderstats"
	stats.Parent = player

	local stage = Instance.new("IntValue")
	stage.Name = "Stage"
	stage.Value = 0
	stage.Parent = stats

	local timeValue = Instance.new("StringValue")
	timeValue.Name = "Time"
	timeValue.Value = "0.0"
	timeValue.Parent = stats
end

local function startRun(player)
	finished[player] = nil
	player:SetAttribute("RunStarted", workspace:GetServerTimeNow())
	player:SetAttribute("FinishTime", nil)
	player:SetAttribute("Won", false)
	setStage(player, 0)
	local pad = checkpoints[0]
	if pad then
		player.RespawnLocation = pad
	end
	refreshCheckpoints(player)
end

local function onCharacterAdded(player, character)
	dying[player] = nil
	local humanoid = character:WaitForChild("Humanoid")
	humanoid.Died:Connect(function()
		task.delay(1.2, function()
			if player.Parent then
				player:LoadCharacter()
			end
		end)
	end)
	task.defer(function()
		teleportToCheckpoint(player)
	end)
end

local function reachCheckpoint(player, stage)
	local current = getStage(player)
	if stage ~= current + 1 and stage ~= current then
		return
	end
	if stage > current then
		setStage(player, stage)
		notifyRemote:FireClient(player, "checkpoint", stage)
	end
	local pad = checkpoints[stage]
	if pad then
		player.RespawnLocation = pad
	end
	refreshCheckpoints(player)
end

local function formatTime(seconds)
	return string.format("%.1f", seconds)
end

local function reachFinish(player)
	if finished[player] then
		return
	end
	if getStage(player) < lastStage then
		notifyRemote:FireClient(player, "need_checkpoints", lastStage)
		return
	end
	finished[player] = true
	local started = player:GetAttribute("RunStarted") or workspace:GetServerTimeNow()
	local elapsed = workspace:GetServerTimeNow() - started
	player:SetAttribute("FinishTime", elapsed)
	player:SetAttribute("Won", true)
	local stats = getLeaderstats(player)
	local timeValue = stats and stats:FindFirstChild("Time")
	if timeValue then
		timeValue.Value = formatTime(elapsed)
	end
	notifyRemote:FireClient(player, "win", elapsed)
end

for stage, pad in pairs(checkpoints) do
	pad.Touched:Connect(function(hit)
		local player = playerFromHit(hit)
		if player then
			reachCheckpoint(player, stage)
		end
	end)
end

for _, hazard in ipairs(hazardsFolder:GetDescendants()) do
	if hazard:IsA("BasePart") then
		hazard.Touched:Connect(function(hit)
			local player = playerFromHit(hit)
			if player then
				killPlayer(player)
			end
		end)
	end
end

for _, spinner in ipairs(spinnersFolder:GetChildren()) do
	if spinner:IsA("BasePart") then
		spinner.Touched:Connect(function(hit)
			local player = playerFromHit(hit)
			if player then
				killPlayer(player)
			end
		end)
	end
end

finishPad.Touched:Connect(function(hit)
	local player = playerFromHit(hit)
	if player then
		reachFinish(player)
	end
end)

local moverState = {}
for _, mover in ipairs(moversFolder:GetChildren()) do
	if mover:IsA("BasePart") then
		local amplitude = mover:FindFirstChild("Amplitude")
		local period = mover:FindFirstChild("Period")
		moverState[mover] = {
			origin = mover.Position,
			amplitude = amplitude and amplitude.Value or 10,
			period = period and period.Value or 4,
			last = mover.CFrame,
		}
	end
end

local faderState = {}
for _, fader in ipairs(fadersFolder:GetChildren()) do
	if fader:IsA("BasePart") then
		local phase = fader:FindFirstChild("Phase")
		faderState[fader] = {
			phase = phase and phase.Value or 0,
		}
	end
end

local spinnerState = {}
for _, spinner in ipairs(spinnersFolder:GetChildren()) do
	if spinner:IsA("BasePart") then
		local speed = spinner:FindFirstChild("Speed")
		spinnerState[spinner] = {
			origin = spinner.CFrame,
			speed = speed and speed.Value or 1.4,
		}
	end
end

RunService.Heartbeat:Connect(function()
	local now = workspace:GetServerTimeNow()

	for mover, state in pairs(moverState) do
		local offset = math.sin(now * (math.pi * 2) / state.period) * state.amplitude
		local newCFrame = CFrame.new(state.origin + Vector3.new(offset, 0, 0))
		local delta = newCFrame * state.last:Inverse()
		mover.CFrame = newCFrame
		state.last = newCFrame

		for _, player in ipairs(Players:GetPlayers()) do
			local character = player.Character
			local root = character and character:FindFirstChild("HumanoidRootPart")
			local humanoid = character and character:FindFirstChildOfClass("Humanoid")
			if root and humanoid and humanoid.Health > 0 then
				local localPos = mover.CFrame:PointToObjectSpace(root.Position)
				local half = mover.Size * 0.5
				if math.abs(localPos.X) <= half.X + 1.5
					and math.abs(localPos.Z) <= half.Z + 1.5
					and localPos.Y > 0
					and localPos.Y < half.Y + 6
				then
					root.CFrame = delta * root.CFrame
				end
			end
		end
	end

	for fader, state in pairs(faderState) do
		local cycle = (now + state.phase) % 3
		local visible = cycle < 1.8
		fader.CanCollide = visible
		fader.Transparency = visible and 0 or 0.75
	end

	for spinner, state in pairs(spinnerState) do
		spinner.CFrame = state.origin * CFrame.Angles(0, now * state.speed, 0)
	end

	for _, player in ipairs(Players:GetPlayers()) do
		if not finished[player] then
			local character = player.Character
			local root = character and character:FindFirstChild("HumanoidRootPart")
			if root and root.Position.Y < -20 then
				killPlayer(player)
			end
			local stats = getLeaderstats(player)
			local timeValue = stats and stats:FindFirstChild("Time")
			local started = player:GetAttribute("RunStarted")
			if timeValue and started then
				timeValue.Value = formatTime(workspace:GetServerTimeNow() - started)
			end
		end
	end
end)

restartRemote.OnServerEvent:Connect(function(player)
	startRun(player)
	player:LoadCharacter()
end)

Players.PlayerAdded:Connect(function(player)
	setupLeaderstats(player)
	startRun(player)
	player.CharacterAdded:Connect(function(character)
		onCharacterAdded(player, character)
	end)
	player:LoadCharacter()
end)

Players.PlayerRemoving:Connect(function(player)
	dying[player] = nil
	finished[player] = nil
end)

for _, player in ipairs(Players:GetPlayers()) do
	setupLeaderstats(player)
	startRun(player)
	player.CharacterAdded:Connect(function(character)
		onCharacterAdded(player, character)
	end)
	if player.Character then
		onCharacterAdded(player, player.Character)
	else
		player:LoadCharacter()
	end
end
