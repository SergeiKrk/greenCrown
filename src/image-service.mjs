import passthrough from 'astro/assets/services/noop'
import sharp from 'astro/assets/services/sharp'

export default {
	...sharp,
	transform(input, options, config) {
		// Existing source images are already compressed.
		const service = options.quality === undefined ? passthrough : sharp
		return service.transform(input, options, config)
	}
}
