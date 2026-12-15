// Config
// ------------
// Description: The configuration file for the website.

export interface Logo {
	src: string
	alt: string
}

export type Mode = 'auto' | 'light' | 'dark'

export interface Config {
	siteTitle: string
	siteDescription: string
	ogImage: string
	logo: Logo
	canonical: boolean
	noindex: boolean
	mode: Mode
	scrollAnimations: boolean
}

export const configData: Config = {
	siteTitle: 'Уход за садом и лечение деревьев в Москве и области — Green Crown',
	siteDescription:
		'Green Crown ухаживает за садами в Москве и Московской области. Обследуем и лечим деревья, обрезаем кроны, защищаем растения от вредителей и озеленяем участки.',
	ogImage: '/og.jpg',
	logo: {
		src: '/logoGreenCrown.png',
		alt: 'GreenCrown logo'
	},
	canonical: true,
	noindex: false,
	mode: 'auto',
	scrollAnimations: true
}
