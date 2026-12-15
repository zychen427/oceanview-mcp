import com.sun.tools.attach.VirtualMachine;
import java.nio.file.*;
import java.util.Properties;

/** Runs outside OceanView. Only accepts the bundled agent next to this class. */
public final class OvAttach {
    public static void main(String[] a) throws Exception {
        if (a.length != 3 || !a[1].matches("status|read|pause|play|step|settings|set:[0-9]{1,5}:[0-9]{1,4}:[0-9]{1,3}:[01]") ||
            !a[2].matches("-?[0-9]+")) throw new IllegalArgumentException("pid action source");
        Path here = Paths.get(OvAttach.class.getProtectionDomain().getCodeSource().getLocation().toURI());
        Path jar = here.resolve("ov-agent.jar").toRealPath();
        Path dir = Files.createTempDirectory("ov-mcp-");
        Path out = dir.resolve("reply.json");
        try {
            VirtualMachine vm = VirtualMachine.attach(a[0]);
            try {
                Properties p = vm.getSystemProperties();
                String home = p.getProperty("java.home","").replace('\\','/').toLowerCase(java.util.Locale.ROOT);
                if (!home.endsWith("/oceanview/_jvm") || !p.getProperty("netbeans.user","").toLowerCase(java.util.Locale.ROOT).contains("oceanview"))
                    throw new IllegalStateException("Not the OceanView bundled JVM");
                try {
                    vm.loadAgent(jar.toString(), a[1]+"|"+a[2]+"|"+out);
                } catch (com.sun.tools.attach.AgentLoadException ex) {
                    // HotSpot 8 returns a bare "0" to newer Attach clients on success.
                    if (!"0".equals(ex.getMessage()) || !Files.isRegularFile(out)) throw ex;
                }
            } finally { vm.detach(); }
            System.out.write(Files.readAllBytes(out));
            System.out.flush();
        } finally {
            Files.deleteIfExists(out);
            Files.deleteIfExists(dir);
        }
    }
}
