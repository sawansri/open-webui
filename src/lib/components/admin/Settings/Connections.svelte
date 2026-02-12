<script lang="ts">
	import { toast } from 'svelte-sonner';
	import { createEventDispatcher, onMount, getContext, tick } from 'svelte';

	const dispatch = createEventDispatcher();

	import { getOllamaConfig, updateOllamaConfig } from '$lib/apis/ollama';
	import { getOpenAIConfig, updateOpenAIConfig, getOpenAIModels } from '$lib/apis/openai';
	import {
		getLemonadeConfig,
		updateLemonadeConfig,
		getLemonadeDiscovery,
		refreshLemonadeDiscovery,
		addLemonadeDiscovery
	} from '$lib/apis/lemonade';
	import { getModels as _getModels, getBackendConfig } from '$lib/apis';
	import { getConnectionsConfig, setConnectionsConfig } from '$lib/apis/configs';

	import { config, models, settings, user } from '$lib/stores';

	import Switch from '$lib/components/common/Switch.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';

	import OpenAIConnection from './Connections/OpenAIConnection.svelte';
	import AddConnectionModal from '$lib/components/AddConnectionModal.svelte';
	import OllamaConnection from './Connections/OllamaConnection.svelte';
	import LemonadeConnection from './Connections/LemonadeConnection.svelte';

	const i18n = getContext('i18n');

	const getModels = async () => {
		const models = await _getModels(
			localStorage.token,
			$config?.features?.enable_direct_connections && ($settings?.directConnections ?? null),
			false,
			true
		);
		return models;
	};

	// External
	let OLLAMA_BASE_URLS = [''];
	let OLLAMA_API_CONFIGS = {};

	let OPENAI_API_KEYS = [''];
	let OPENAI_API_BASE_URLS = [''];
	let OPENAI_API_CONFIGS = {};

	let LEMONADE_API_KEYS = [''];
	let LEMONADE_API_BASE_URLS = [''];
	let LEMONADE_API_CONFIGS = {};
	let ENABLE_LEMONADE_DISCOVERY: null | boolean = null;
	let lemonadeDiscovery = [];
	let lemonadeDiscoveryLoading = false;

	let ENABLE_OPENAI_API: null | boolean = null;
	let ENABLE_LEMONADE_API: null | boolean = null;
	let ENABLE_OLLAMA_API: null | boolean = null;

	let connectionsConfig = null;

	let pipelineUrls = {};
	let showAddOpenAIConnectionModal = false;
	let showAddLemonadeConnectionModal = false;
	let showAddOllamaConnectionModal = false;

	const updateOpenAIHandler = async () => {
		if (ENABLE_OPENAI_API !== null) {
			// Remove trailing slashes
			OPENAI_API_BASE_URLS = OPENAI_API_BASE_URLS.map((url) => url.replace(/\/$/, ''));

			// Check if API KEYS length is same than API URLS length
			if (OPENAI_API_KEYS.length !== OPENAI_API_BASE_URLS.length) {
				// if there are more keys than urls, remove the extra keys
				if (OPENAI_API_KEYS.length > OPENAI_API_BASE_URLS.length) {
					OPENAI_API_KEYS = OPENAI_API_KEYS.slice(0, OPENAI_API_BASE_URLS.length);
				}

				// if there are more urls than keys, add empty keys
				if (OPENAI_API_KEYS.length < OPENAI_API_BASE_URLS.length) {
					const diff = OPENAI_API_BASE_URLS.length - OPENAI_API_KEYS.length;
					for (let i = 0; i < diff; i++) {
						OPENAI_API_KEYS.push('');
					}
				}
			}

			const res = await updateOpenAIConfig(localStorage.token, {
				ENABLE_OPENAI_API: ENABLE_OPENAI_API,
				OPENAI_API_BASE_URLS: OPENAI_API_BASE_URLS,
				OPENAI_API_KEYS: OPENAI_API_KEYS,
				OPENAI_API_CONFIGS: OPENAI_API_CONFIGS
			}).catch((error) => {
				toast.error(`${error}`);
			});

			if (res) {
				toast.success($i18n.t('OpenAI API settings updated'));
				await models.set(await getModels());
			}
		}
	};

	const updateLemonadeHandler = async () => {
		if (ENABLE_LEMONADE_API !== null) {
			// Remove trailing slashes
			LEMONADE_API_BASE_URLS = LEMONADE_API_BASE_URLS.map((url) => url.replace(/\/$/, ''));

			// Check if API KEYS length is same than API URLS length
			if (LEMONADE_API_KEYS.length !== LEMONADE_API_BASE_URLS.length) {
				if (LEMONADE_API_KEYS.length > LEMONADE_API_BASE_URLS.length) {
					LEMONADE_API_KEYS = LEMONADE_API_KEYS.slice(0, LEMONADE_API_BASE_URLS.length);
				}

				if (LEMONADE_API_KEYS.length < LEMONADE_API_BASE_URLS.length) {
					const diff = LEMONADE_API_BASE_URLS.length - LEMONADE_API_KEYS.length;
					for (let i = 0; i < diff; i++) {
						LEMONADE_API_KEYS.push('');
					}
				}
			}

			const res = await updateLemonadeConfig(localStorage.token, {
				ENABLE_LEMONADE_API: ENABLE_LEMONADE_API,
				LEMONADE_API_BASE_URLS: LEMONADE_API_BASE_URLS,
				LEMONADE_API_KEYS: LEMONADE_API_KEYS,
				LEMONADE_API_CONFIGS: LEMONADE_API_CONFIGS,
				...(ENABLE_LEMONADE_DISCOVERY !== null
					? { ENABLE_LEMONADE_DISCOVERY }
					: {})
			}).catch((error) => {
				toast.error(`${error}`);
			});

			if (res) {
				toast.success($i18n.t('Lemonade API settings updated'));
				await models.set(await getModels());
			}
		}
	};

	const loadLemonadeDiscovery = async (refresh = false) => {
		lemonadeDiscoveryLoading = true;
		const res = await (refresh
			? refreshLemonadeDiscovery(localStorage.token)
			: getLemonadeDiscovery(localStorage.token)
		).catch((error) => {
			toast.error(`${error}`);
		});

		if (res?.data) {
			lemonadeDiscovery = res.data;
		}

		lemonadeDiscoveryLoading = false;
	};

	const addDiscoveredLemonade = async (entry) => {
		const res = await addLemonadeDiscovery(localStorage.token, {
			url: entry.url
		}).catch((error) => {
			toast.error(`${error}`);
		});

		if (res) {
			LEMONADE_API_BASE_URLS = res.LEMONADE_API_BASE_URLS;
			LEMONADE_API_KEYS = res.LEMONADE_API_KEYS;
			LEMONADE_API_CONFIGS = res.LEMONADE_API_CONFIGS;
			await updateLemonadeHandler();
		}
	};

	const updateOllamaHandler = async () => {
		if (ENABLE_OLLAMA_API !== null) {
			// Remove trailing slashes
			OLLAMA_BASE_URLS = OLLAMA_BASE_URLS.map((url) => url.replace(/\/$/, ''));

			const res = await updateOllamaConfig(localStorage.token, {
				ENABLE_OLLAMA_API: ENABLE_OLLAMA_API,
				OLLAMA_BASE_URLS: OLLAMA_BASE_URLS,
				OLLAMA_API_CONFIGS: OLLAMA_API_CONFIGS
			}).catch((error) => {
				toast.error(`${error}`);
			});

			if (res) {
				toast.success($i18n.t('Ollama API settings updated'));
				await models.set(await getModels());
			}
		}
	};

	const updateConnectionsHandler = async () => {
		const res = await setConnectionsConfig(localStorage.token, connectionsConfig).catch((error) => {
			toast.error(`${error}`);
		});

		if (res) {
			toast.success($i18n.t('Connections settings updated'));
			await models.set(await getModels());
			await config.set(await getBackendConfig());
		}
	};

	const addOpenAIConnectionHandler = async (connection) => {
		OPENAI_API_BASE_URLS = [...OPENAI_API_BASE_URLS, connection.url];
		OPENAI_API_KEYS = [...OPENAI_API_KEYS, connection.key];
		OPENAI_API_CONFIGS[OPENAI_API_BASE_URLS.length - 1] = connection.config;

		await updateOpenAIHandler();
	};

	const addLemonadeConnectionHandler = async (connection) => {
		LEMONADE_API_BASE_URLS = [...LEMONADE_API_BASE_URLS, connection.url];
		LEMONADE_API_KEYS = [...LEMONADE_API_KEYS, connection.key];
		LEMONADE_API_CONFIGS[LEMONADE_API_BASE_URLS.length - 1] = connection.config;

		await updateLemonadeHandler();
	};

	const addOllamaConnectionHandler = async (connection) => {
		OLLAMA_BASE_URLS = [...OLLAMA_BASE_URLS, connection.url];
		OLLAMA_API_CONFIGS[OLLAMA_BASE_URLS.length - 1] = {
			...connection.config,
			key: connection.key
		};

		await updateOllamaHandler();
	};

	onMount(async () => {
		if ($user?.role === 'admin') {
			let ollamaConfig = {};
			let openaiConfig = {};
			let lemonadeConfig = {};

			await Promise.all([
				(async () => {
					ollamaConfig = await getOllamaConfig(localStorage.token);
				})(),
				(async () => {
					openaiConfig = await getOpenAIConfig(localStorage.token);
				})(),
				(async () => {
					lemonadeConfig = await getLemonadeConfig(localStorage.token);
				})(),
				(async () => {
					connectionsConfig = await getConnectionsConfig(localStorage.token);
				})()
			]);

			ENABLE_OPENAI_API = openaiConfig.ENABLE_OPENAI_API;
			ENABLE_LEMONADE_API = lemonadeConfig.ENABLE_LEMONADE_API;
			ENABLE_OLLAMA_API = ollamaConfig.ENABLE_OLLAMA_API;
			ENABLE_LEMONADE_DISCOVERY = lemonadeConfig.ENABLE_LEMONADE_DISCOVERY ?? false;

			OPENAI_API_BASE_URLS = openaiConfig.OPENAI_API_BASE_URLS;
			OPENAI_API_KEYS = openaiConfig.OPENAI_API_KEYS;
			OPENAI_API_CONFIGS = openaiConfig.OPENAI_API_CONFIGS;

			LEMONADE_API_BASE_URLS = lemonadeConfig.LEMONADE_API_BASE_URLS;
			LEMONADE_API_KEYS = lemonadeConfig.LEMONADE_API_KEYS;
			LEMONADE_API_CONFIGS = lemonadeConfig.LEMONADE_API_CONFIGS;

			OLLAMA_BASE_URLS = ollamaConfig.OLLAMA_BASE_URLS;
			OLLAMA_API_CONFIGS = ollamaConfig.OLLAMA_API_CONFIGS;

			if (ENABLE_OPENAI_API) {
				// get url and idx
				for (const [idx, url] of OPENAI_API_BASE_URLS.entries()) {
					if (!OPENAI_API_CONFIGS[idx]) {
						// Legacy support, url as key
						OPENAI_API_CONFIGS[idx] = OPENAI_API_CONFIGS[url] || {};
					}
				}

				OPENAI_API_BASE_URLS.forEach(async (url, idx) => {
					OPENAI_API_CONFIGS[idx] = OPENAI_API_CONFIGS[idx] || {};
					if (!(OPENAI_API_CONFIGS[idx]?.enable ?? true)) {
						return;
					}
					const res = await getOpenAIModels(localStorage.token, idx);
					if (res.pipelines) {
						pipelineUrls[url] = true;
					}
				});
			}

			if (ENABLE_OLLAMA_API) {
				for (const [idx, url] of OLLAMA_BASE_URLS.entries()) {
					if (!OLLAMA_API_CONFIGS[idx]) {
						OLLAMA_API_CONFIGS[idx] = OLLAMA_API_CONFIGS[url] || {};
					}
				}
			}

			if (ENABLE_LEMONADE_API) {
				for (const [idx, url] of LEMONADE_API_BASE_URLS.entries()) {
					if (!LEMONADE_API_CONFIGS[idx]) {
						LEMONADE_API_CONFIGS[idx] = LEMONADE_API_CONFIGS[url] || {};
					}
				}
				if (ENABLE_LEMONADE_DISCOVERY) {
					await loadLemonadeDiscovery(false);
				}
			}
		}
	});

	const submitHandler = async () => {
		updateOpenAIHandler();
		updateLemonadeHandler();
		updateOllamaHandler();

		dispatch('save');

		await config.set(await getBackendConfig());
	};
</script>

<AddConnectionModal
	bind:show={showAddOpenAIConnectionModal}
	onSubmit={addOpenAIConnectionHandler}
/>

<AddConnectionModal
	lemonade
	bind:show={showAddLemonadeConnectionModal}
	onSubmit={addLemonadeConnectionHandler}
/>

<AddConnectionModal
	ollama
	bind:show={showAddOllamaConnectionModal}
	onSubmit={addOllamaConnectionHandler}
/>

<form class="flex flex-col h-full justify-between text-sm" on:submit|preventDefault={submitHandler}>
	<div class=" overflow-y-scroll scrollbar-hidden h-full">
		{#if ENABLE_OPENAI_API !== null && ENABLE_LEMONADE_API !== null && ENABLE_OLLAMA_API !== null && connectionsConfig !== null}
			<div class="mb-3.5">
				<div class=" mt-0.5 mb-2.5 text-base font-medium">{$i18n.t('General')}</div>

				<hr class=" border-gray-100/30 dark:border-gray-850/30 my-2" />

				<div class="my-2">
					<div class="mt-2 space-y-2">
						<div class="flex justify-between items-center text-sm">
							<div class="  font-medium">{$i18n.t('OpenAI API')}</div>

							<div class="flex items-center">
								<div class="">
									<Switch
										bind:state={ENABLE_OPENAI_API}
										on:change={async () => {
											updateOpenAIHandler();
										}}
									/>
								</div>
							</div>
						</div>

						{#if ENABLE_OPENAI_API}
							<div class="">
								<div class="flex justify-between items-center">
									<div class="font-medium text-xs">{$i18n.t('Manage OpenAI API Connections')}</div>

									<Tooltip content={$i18n.t(`Add Connection`)}>
										<button
											class="px-1"
											on:click={() => {
												showAddOpenAIConnectionModal = true;
											}}
											type="button"
										>
											<Plus />
										</button>
									</Tooltip>
								</div>

								<div class="flex flex-col gap-1.5 mt-1.5">
									{#each OPENAI_API_BASE_URLS as url, idx}
										<OpenAIConnection
											bind:url={OPENAI_API_BASE_URLS[idx]}
											bind:key={OPENAI_API_KEYS[idx]}
											bind:config={OPENAI_API_CONFIGS[idx]}
											pipeline={pipelineUrls[url] ? true : false}
											onSubmit={() => {
												updateOpenAIHandler();
											}}
											onDelete={() => {
												OPENAI_API_BASE_URLS = OPENAI_API_BASE_URLS.filter(
													(url, urlIdx) => idx !== urlIdx
												);
												OPENAI_API_KEYS = OPENAI_API_KEYS.filter((key, keyIdx) => idx !== keyIdx);

												let newConfig = {};
												OPENAI_API_BASE_URLS.forEach((url, newIdx) => {
													newConfig[newIdx] =
														OPENAI_API_CONFIGS[newIdx < idx ? newIdx : newIdx + 1];
												});
												OPENAI_API_CONFIGS = newConfig;
												updateOpenAIHandler();
											}}
										/>
									{/each}
								</div>
							</div>
						{/if}
					</div>
				</div>

				<div class="my-2">
					<div class="mt-2 space-y-2">
						<div class="flex justify-between items-center text-sm">
							<div class="  font-medium">{$i18n.t('Lemonade API')}</div>

							<div class="flex items-center">
								<div class="">
									<Switch
										bind:state={ENABLE_LEMONADE_API}
										on:change={async () => {
											updateLemonadeHandler();
										}}
									/>
								</div>
							</div>
						</div>

						{#if ENABLE_LEMONADE_API}
							<div class="">
								<div class="flex justify-between items-center">
									<div class="font-medium text-xs">{$i18n.t('Manage Lemonade API Connections')}</div>

									<Tooltip content={$i18n.t(`Add Connection`)}>
										<button
											class="px-1"
											on:click={() => {
												showAddLemonadeConnectionModal = true;
											}}
											type="button"
										>
											<Plus />
										</button>
									</Tooltip>
								</div>

								<div class="flex flex-col gap-1.5 mt-1.5">
									{#each LEMONADE_API_BASE_URLS as url, idx}
										<LemonadeConnection
											bind:url={LEMONADE_API_BASE_URLS[idx]}
											bind:key={LEMONADE_API_KEYS[idx]}
											bind:config={LEMONADE_API_CONFIGS[idx]}
											onSubmit={() => {
												updateLemonadeHandler();
											}}
											onDelete={() => {
												LEMONADE_API_BASE_URLS = LEMONADE_API_BASE_URLS.filter(
													(url, urlIdx) => idx !== urlIdx
												);
												LEMONADE_API_KEYS = LEMONADE_API_KEYS.filter(
													(key, keyIdx) => idx !== keyIdx
												);

												let newConfig = {};
												LEMONADE_API_BASE_URLS.forEach((url, newIdx) => {
													newConfig[newIdx] =
														LEMONADE_API_CONFIGS[newIdx < idx ? newIdx : newIdx + 1];
												});
												LEMONADE_API_CONFIGS = newConfig;
												updateLemonadeHandler();
											}}
										/>
									{/each}
								</div>

								<div class="mt-3">
									<div class="flex justify-between items-center text-sm">
										<div class="font-medium">{$i18n.t('Lemonade Discovery')}</div>
										<div class="flex items-center gap-2">
											<Switch
												bind:state={ENABLE_LEMONADE_DISCOVERY}
												on:change={async () => {
													await updateLemonadeHandler();
													if (ENABLE_LEMONADE_DISCOVERY) {
														await loadLemonadeDiscovery(true);
													} else {
														lemonadeDiscovery = [];
													}
												}}
											/>
											<Tooltip content={$i18n.t('Refresh discovery')}>
												<button
													class="px-1"
													on:click={async () => {
														await loadLemonadeDiscovery(true);
													}}
													type="button"
													disabled={!ENABLE_LEMONADE_DISCOVERY}
												>
													{#if lemonadeDiscoveryLoading}
														<Spinner size="xs" />
													{:else}
														<Plus />
													{/if}
												</button>
											</Tooltip>
										</div>
									</div>

									{#if ENABLE_LEMONADE_DISCOVERY}
										<div class="mt-2 space-y-2">
											{#if lemonadeDiscovery.length === 0}
												<div class="text-xs text-gray-500">{$i18n.t('No Lemonade servers discovered')}</div>
											{:else}
												{#each lemonadeDiscovery as entry}
													<div class="flex items-center justify-between gap-2 rounded-md border border-gray-100/40 dark:border-gray-850/60 px-2 py-1.5">
														<div class="flex flex-col text-xs">
															<div class="font-medium">{entry.hostname} ({entry.ip})</div>
															<div class="text-gray-500">{entry.url}</div>
														</div>
														<button
															class="px-2 py-1 text-xs rounded-md bg-gray-100 dark:bg-gray-850"
															on:click={() => addDiscoveredLemonade(entry)}
															type="button"
														>
															{$i18n.t('Add')}
														</button>
													</div>
												{/each}
											{/if}
										</div>
									{/if}
								</div>
							</div>
						{/if}
					</div>
				</div>

				<div class=" my-2">
					<div class="flex justify-between items-center text-sm mb-2">
						<div class="  font-medium">{$i18n.t('Ollama API')}</div>

						<div class="mt-1">
							<Switch
								bind:state={ENABLE_OLLAMA_API}
								on:change={async () => {
									updateOllamaHandler();
								}}
							/>
						</div>
					</div>

					{#if ENABLE_OLLAMA_API}
						<div class="">
							<div class="flex justify-between items-center">
								<div class="font-medium text-xs">{$i18n.t('Manage Ollama API Connections')}</div>

								<Tooltip content={$i18n.t(`Add Connection`)}>
									<button
										class="px-1"
										on:click={() => {
											showAddOllamaConnectionModal = true;
										}}
										type="button"
									>
										<Plus />
									</button>
								</Tooltip>
							</div>

							<div class="flex w-full gap-1.5">
								<div class="flex-1 flex flex-col gap-1.5 mt-1.5">
									{#each OLLAMA_BASE_URLS as url, idx}
										<OllamaConnection
											bind:url={OLLAMA_BASE_URLS[idx]}
											bind:config={OLLAMA_API_CONFIGS[idx]}
											{idx}
											onSubmit={() => {
												updateOllamaHandler();
											}}
											onDelete={() => {
												OLLAMA_BASE_URLS = OLLAMA_BASE_URLS.filter((url, urlIdx) => idx !== urlIdx);

												let newConfig = {};
												OLLAMA_BASE_URLS.forEach((url, newIdx) => {
													newConfig[newIdx] =
														OLLAMA_API_CONFIGS[newIdx < idx ? newIdx : newIdx + 1];
												});
												OLLAMA_API_CONFIGS = newConfig;
											}}
										/>
									{/each}
								</div>
							</div>

							<div class="mt-1 text-xs text-gray-400 dark:text-gray-500">
								{$i18n.t('Trouble accessing Ollama?')}
								<a
									class=" text-gray-300 font-medium underline"
									href="https://github.com/open-webui/open-webui#troubleshooting"
									target="_blank"
								>
									{$i18n.t('Click here for help.')}
								</a>
							</div>
						</div>
					{/if}
				</div>

				<div class="my-2">
					<div class="flex justify-between items-center text-sm">
						<div class="  font-medium">{$i18n.t('Direct Connections')}</div>

						<div class="flex items-center">
							<div class="">
								<Switch
									bind:state={connectionsConfig.ENABLE_DIRECT_CONNECTIONS}
									on:change={async () => {
										updateConnectionsHandler();
									}}
								/>
							</div>
						</div>
					</div>

					<div class="mt-1 text-xs text-gray-400 dark:text-gray-500">
						{$i18n.t(
							'Direct Connections allow users to connect to their own OpenAI compatible API endpoints.'
						)}
					</div>
				</div>

				<hr class=" border-gray-100/30 dark:border-gray-850/30 my-2" />

				<div class="my-2">
					<div class="flex justify-between items-center text-sm">
						<div class=" text-xs font-medium">{$i18n.t('Cache Base Model List')}</div>

						<div class="flex items-center">
							<div class="">
								<Switch
									bind:state={connectionsConfig.ENABLE_BASE_MODELS_CACHE}
									on:change={async () => {
										updateConnectionsHandler();
									}}
								/>
							</div>
						</div>
					</div>

					<div class="mt-1 text-xs text-gray-400 dark:text-gray-500">
						{$i18n.t(
							'Base Model List Cache speeds up access by fetching base models only at startup or on settings save—faster, but may not show recent base model changes.'
						)}
					</div>
				</div>
			</div>
		{:else}
			<div class="flex h-full justify-center">
				<div class="my-auto">
					<Spinner className="size-6" />
				</div>
			</div>
		{/if}
	</div>

	<div class="flex justify-end pt-3 text-sm font-medium">
		<button
			class="px-3.5 py-1.5 text-sm font-medium bg-black hover:bg-gray-900 text-white dark:bg-white dark:text-black dark:hover:bg-gray-100 transition rounded-full"
			type="submit"
		>
			{$i18n.t('Save')}
		</button>
	</div>
</form>
