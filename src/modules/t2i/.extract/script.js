import { useT2i } from '../modules/t2i/composables/useT2i.js'
import T2iHeader from '../modules/t2i/components/T2iHeader.vue'
import T2iProgress from '../modules/t2i/components/T2iProgress.vue'
import T2iLocalParams from '../modules/t2i/components/T2iLocalParams.vue'
import T2iOnlineParams from '../modules/t2i/components/T2iOnlineParams.vue'
import T2iResultsPanel from '../modules/t2i/components/T2iResultsPanel.vue'
import T2iComicPanel from '../modules/t2i/components/T2iComicPanel.vue'
import T2iPreviewDialog from '../modules/t2i/components/T2iPreviewDialog.vue'
import T2iImportDialog from '../modules/t2i/components/T2iImportDialog.vue'

const { mode } = useT2i()