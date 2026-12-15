package local.oceanview.mcp.v3;

import java.awt.EventQueue;
import java.lang.instrument.Instrumentation;
import java.lang.reflect.*;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;

/** A single request in the OceanView JVM. No class rewriting, no listener. */
public final class OvBridge {
    private static final String CORE = "com.oceanoptics.oceanview.core.";
    private static Class<?> manager;

    public static synchronized void agentmain(String arg, Instrumentation inst) throws Exception {
        String[] a = arg.split("\\|", 3);
        Path out = Paths.get(a[2]);
        String reply;
        try {
            if (manager == null) {
                for (Class<?> c : inst.getAllLoadedClasses())
                    if (c.getName().equals(CORE+"managers.AcquisitionManager")) manager = c;
            }
            if (manager == null) throw new IllegalStateException("Open a project with an acquisition node first");
            FutureTask<Map<String,Object>> task = new FutureTask<>(() -> request(a[0], Integer.parseInt(a[1])));
            EventQueue.invokeLater(task);
            try { reply = json(task.get(5, TimeUnit.SECONDS)); }
            finally { task.cancel(false); }
        } catch (Exception | LinkageError e) {
            Throwable cause = e;
            while (cause.getCause()!=null && cause!=cause.getCause()) cause=cause.getCause();
            reply=json(Collections.singletonMap("error",cause.toString()));
        }
        Files.write(out, reply.getBytes(StandardCharsets.UTF_8),StandardOpenOption.CREATE_NEW);
    }

    private static Object get(Object obj,String method) throws Exception {
        return obj.getClass().getMethod(method).invoke(obj);
    }
    private static Class<?> core(String name) throws Exception {
        return manager.getClassLoader().loadClass(CORE+name);
    }

    private static final String[] PANELS = {"IntegrationTimeArtifactFeatureControl",
        "ScansToAverageControl", "SpectrometerBoxcarControl", "ShutterLightFilterFeatureControl"};
    private static final String[] KEYS = {"integration_ms","scans","boxcar","shutter_open"};
    private static final String[] FIELDS = {"IntegrationTimeSeconds","ScansToAverage","BoxcarWidth","Open"};

    private static Map<String,Object> values(Object[] panels) throws Exception {
        Map<String,Object> result=new LinkedHashMap<>();
        for(int i=0;i<4;i++) {
            if(panels[i]==null) throw new IllegalStateException("Control unavailable: "+PANELS[i]);
            Object context=get(panels[i],"getCurrentContext");
            Object value=get(context,(i==3?"is":"get")+FIELDS[i]);
            if(i==0) value=Math.round(((Number)value).doubleValue()*1000);
            result.put(KEYS[i],value);
        }
        return result;
    }

    private static void update(Object panel,int i,Object value) throws Exception {
        Object ctx=get(panel,"getCurrentContext");
        if(i==0) value=((Number)value).doubleValue()/1000.0;
        if(i==1 || i==2) value=((Number)value).intValue();
        ctx.getClass().getMethod("set"+FIELDS[i],i==0?double.class:i==3?boolean.class:int.class).invoke(ctx,value);
        Class<?> type=ctx.getClass().getClassLoader().loadClass("com.oceanoptics.oceanview.driverlayer.interfaces.FeatureContext");
        panel.getClass().getMethod("applyContext",type,boolean.class).invoke(panel,ctx,true);
    }

    private static void settings(Object node,String op,Map<String,Object> r) throws Exception {
        Object[] panels=new Object[4];
        for(Object el:(List<?>)get(get(node,"getAcquisitionFeatureList"),"getElements")) {
            for(Object panel:(List<?>)get(el,"getControls")) {
                for(int i=0;i<4;i++) if(PANELS[i].equals(panel.getClass().getSimpleName())) {
                    if(panels[i]!=null && panels[i]!=panel) throw new IllegalStateException("Ambiguous "+PANELS[i]);
                    panels[i]=panel;
                }
            }
        }
        Map<String,Object> before=values(panels);
        r.put("settings",before);
        if(op.equals("settings")) return;
        String[] parts=op.split(":");
        int ms=Integer.parseInt(parts[1]), scans=Integer.parseInt(parts[2]), width=Integer.parseInt(parts[3]);
        if(ms<1 || ms>10000 || scans<1 || scans>100 || ms*scans>10000 || width>50)
            throw new IllegalArgumentException("Parameters outside MCP simulator limits");
        Object[] next={(long)ms,scans,width,parts[4].equals("1")};
        try {
            for(int i=0;i<4;i++) if(!next[i].equals(before.get(KEYS[i]))) update(panels[i],i,next[i]);
            Map<String,Object> after=values(panels);
            for(int i=0;i<4;i++) if(!next[i].equals(after.get(KEYS[i])))
                throw new IllegalStateException("Readback mismatch: "+KEYS[i]);
            r.put("before",before);
            r.put("settings",after);
        } catch(Exception e) {
            for(int i=0;i<4;i++) update(panels[i],i,before.get(KEYS[i]));
            throw e;
        }
    }

    private static Map<String,Object> request(String op, int id) throws Exception {
        Object[] nodes = (Object[])manager.getMethod("getAllNodes").invoke(null);
        Map<String,Object> r = new LinkedHashMap<>();
        Object dm = core("managers.DeviceManager").getMethod("getInstance").invoke(null);
        List<Object> devices = new ArrayList<>();
        for(Object dev : (Object[])get(dm,"getOpenDevices")) {
            Map<String,Object> d = new LinkedHashMap<>();
            d.put("driver",dev.getClass().getName());
            d.put("model",get(dev,"getModelName"));
            d.put("name",get(dev,"getName"));
            devices.add(d);
        }
        r.put("devices",devices);
        List<Object> states = new ArrayList<>();
        Object selected=null;
        for (Object node : nodes) {
            Map<String,Object> info = new LinkedHashMap<>();
            int source=(Integer)get(node,"getSourceID");
            info.put("source_id",source);
            info.put("state",String.valueOf(get(node,"getAcquisitionState")));
            info.put("feature", get(node,"getFeatureName"));
            Object data = get(node,"getData");
            info.put("data_class",data==null?null:data.getClass().getName());
            states.add(info);
            if(source==id) {
                if(selected!=null) throw new IllegalStateException("Ambiguous ID");
                selected=node;
            }
        }
        r.put("nodes",states);
        if(op.equals("status")) return r;
        if(selected==null) throw new IllegalArgumentException("Unknown source ID, refresh status");
        if(op.equals("read")) {
            Object data=get(selected,"getData");
            if(data==null) throw new IllegalStateException("No frame available");
            Object ts=get(data,"getTimestamp");
            if(ts!=null && Boolean.TRUE.equals(get(ts,"hasEpoch"))) r.put("timestamp_ms",get(ts,"systemTimeMillis"));
            List<Object> axes = new ArrayList<>();
            if(!data.getClass().getName().equals("com.oceanoptics.oceanview.driverlayer.data.SpectrumData"))
                throw new IllegalStateException("Expected SpectrumData");
            Class<?> adapterType=data.getClass().getClassLoader().loadClass(
                "com.oceanoptics.oceanview.driverlayer.data.XYDoubleArrayDataAdapter");
            Class<?> base=data.getClass().getClassLoader().loadClass(
                "com.oceanoptics.oceanview.driverlayer.baseclasses.Data");
            Object adapter=adapterType.getMethod("create",base).invoke(null,data);
            for(int i=0;i<2;i++) {
                Object q=adapterType.getMethod("getNamedQuantity",int.class).invoke(adapter,i);
                Map<String,Object> axis=new LinkedHashMap<>();
                Object unit=get(q,"getUnitDescriptor");
                if(unit!=null) {
                    axis.put("name",get(unit,"getQuantityName"));
                    axis.put("unit",get(unit,"getUnitAbbreviation"));
                }
                Object v=adapterType.getMethod("getValuesAsDoubleArray",int.class).invoke(adapter,i);
                if(!(v instanceof double[]) || ((double[])v).length>100000)
                    throw new IllegalStateException("Expected <=100000 double values per axis");
                axis.put("values",((double[])v).clone());
                axes.add(axis);
            }
            r.put("axes",axes);
            Object meta=get(data,"getMetadata");
            Map<String,Object> props=new TreeMap<>();
            if(meta!=null) for(Object key : (Set<?>)get(meta,"getAllKeys")) {
                String k=key.toString();
                props.put(k,meta.getClass().getMethod("getProperty",String.class).invoke(meta,k));
            }
            r.put("metadata",props);
            return r;
        }
        if(nodes.length!=1 || devices.size()!=1) throw new IllegalStateException("Global controls require one node and one device");
        if(!((Map<?,?>)devices.get(0)).get("driver").toString().contains(".devsim."))
            throw new IllegalStateException("This build only controls the simulator");
        String state=String.valueOf(get(selected,"getAcquisitionState"));
        if(op.equals("settings") || op.startsWith("set:")) {
            if(!state.equals("FREE_RUNNING") && !state.equals("PAUSED"))
                throw new IllegalStateException("Source busy");
            settings(selected,op,r);
            return r;
        }
        String action;
        switch(op) {
            case "pause": action="PauseAllAction"; break;
            case "play": action="PlayAllAction"; break;
            case "step": action="StepAllAction"; break;
            default: throw new IllegalArgumentException("Unknown action");
        }
        if(!state.equals(op.equals("pause")?"FREE_RUNNING":"PAUSED"))
            throw new IllegalStateException("Unexpected state: "+state);
        java.awt.event.ActionListener listener = (java.awt.event.ActionListener)
            core("action."+action).getConstructor().newInstance();
        listener.actionPerformed(new java.awt.event.ActionEvent(selected,1001,op));
        r.put("submitted",op);
        return r;
    }

    private static String json(Object x) {
        if(x==null || x instanceof Number || x instanceof Boolean) return String.valueOf(x);
        if(x instanceof Map) {
            StringJoiner s=new StringJoiner(",","{","}");
            for(Map.Entry<?,?> e: ((Map<?,?>)x).entrySet()) s.add(json(e.getKey())+":"+json(e.getValue()));
            return s.toString();
        }
        if(x instanceof List) {
            StringJoiner s=new StringJoiner(",","[","]");
            for(Object v:(List<?>)x) s.add(json(v));
            return s.toString();
        }
        if(x instanceof double[]) {
            StringBuilder b = new StringBuilder("[");
            for(double v:(double[])x) {
                if(b.length()>1) b.append(',');
                b.append(Double.isFinite(v)?Double.toString(v):"null");
            }
            return b.append(']').toString();
        }
        StringBuilder b=new StringBuilder("\"");
        for(char c:x.toString().toCharArray()) {
            if(c=='"' || c=='\\') b.append('\\');
            if(c<32) b.append(String.format("\\u%04x",(int)c)); else b.append(c);
        }
        return b.append('"').toString();
    }
}
