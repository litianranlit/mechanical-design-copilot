"""本页三维视角。仅传递本地生成的图表标识，不插入输入文本或模型回复。"""
import streamlit as st


remember_camera = st.components.v2.component("beam_camera", js="""
let saved;
let generation = 0;
export default function({data}) {
    const token = ++generation;
    if (!data || data.revision !== saved?.revision) saved = undefined;
    if (!data) return;

    // Streamlit 在图的数据改变时重建 Plotly。只等待本次图形，不修改二维图。
    let frame;
    let plot;
    let listener;
    let attempts = 0;
    function connect() {
        if (generation !== token || attempts++ > 240) return;
        plot = [...document.querySelectorAll('.st-key-comparison .js-plotly-plot')]
            .find(p => p.layout?.meta?.beamScene === data.scene);
        const scene = plot?._fullLayout?.scene?._scene;
        if (!scene || !plot.on) {
            frame = requestAnimationFrame(connect);
            return;
        }
        // 不同版本缺少相机接口时，仍可按原预设查看和旋转。
        if (!scene.getCamera || !scene.setViewport || !scene.saveLayout) return;
        if (saved) {
            scene.setViewport({camera: saved.camera, aspectratio: plot._fullLayout.scene.aspectratio});
            scene.saveLayout(plot.layout);
            scene.glplot?.redraw?.();
        }
        listener = event => {
            if (generation === token && event['scene.camera']) {
                saved = {revision: data.revision, camera: scene.getCamera()};
            }
        };
        plot.on('plotly_relayout', listener);
    }
    frame = requestAnimationFrame(connect);
    return () => {
        cancelAnimationFrame(frame);
        if (listener) plot.removeListener?.('plotly_relayout', listener);
    };
}
""")
