// SPDX-License-Identifier: GPL-3.0-or-later
// Checks a cad2mosim-mod model after Unity imports it, using only Unity's own API (no MoSim code).
// Copy into any Unity project's Assets/<folder>/Editor, then run Unity in batch mode with
//   -executeMethod Cad2MosimModTest.ModelCheck.Run -checkModel <Assets/...fbx> -checkOut <folder>
// It writes check.json (every object's name, parent, local pose, world bounds, materials), pictures, and joints.txt: each
// mechanism on a real physics joint with one free axis, driven partway into its limits.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;

namespace Cad2MosimModTest
{
    public static class ModelCheck
    {
        static string Arg(string name)
        {
            var a = Environment.GetCommandLineArgs();
            int i = Array.IndexOf(a, name);
            return i >= 0 && i + 1 < a.Length ? a[i + 1] : null;
        }

        static string V(Vector3 v) => string.Format(CultureInfo.InvariantCulture, "[{0:R},{1:R},{2:R}]", v.x, v.y, v.z);

        public static void Run()
        {
            try
            {
                Check(Arg("-checkModel"), Arg("-checkOut"));
                Joints(Arg("-checkModel"), Arg("-checkOut"));
                EditorApplication.Exit(0);
            }
            catch (Exception e)
            {
                Debug.LogException(e);
                EditorApplication.Exit(1);
            }
        }

        static void Check(string model, string outFolder)
        {
            Directory.CreateDirectory(outFolder);
            var asset = AssetDatabase.LoadAssetAtPath<GameObject>(model);
            if (asset == null) throw new Exception("Unity did not import " + model);
            var importer = (ModelImporter)AssetImporter.GetAtPath(model);
            var go = UnityEngine.Object.Instantiate(asset);
            go.name = asset.name;
            var sb = new StringBuilder("{\"importer\":{\"materialImportMode\":\"" + importer.materialImportMode + "\",\"fileScale\":" +
                                       importer.fileScale.ToString("R", CultureInfo.InvariantCulture) + "},\"objects\":[\n");
            var meshes = new HashSet<Mesh>();
            int i = 0;
            foreach (var t in go.GetComponentsInChildren<Transform>(true))
            {
                var r = t.GetComponent<MeshRenderer>();
                var f = t.GetComponent<MeshFilter>();
                if (f) meshes.Add(f.sharedMesh);
                sb.Append(i++ > 0 ? ",\n" : "");
                sb.Append("{\"path\":\"" + AnimationUtility.CalculateTransformPath(t, go.transform) + "\",\"pos\":" + V(t.localPosition) +
                          ",\"rot\":" + V(t.localEulerAngles) + ",\"scale\":" + V(t.localScale));
                if (r) sb.Append(",\"min\":" + V(r.bounds.min) + ",\"max\":" + V(r.bounds.max) + ",\"triangles\":" + f.sharedMesh.triangles.Length / 3 +
                                 ",\"materials\":[" + string.Join(",", r.sharedMaterials.Select(m => "\"" + m.name + "|" + m.shader.name + "|" + ColorUtility.ToHtmlStringRGB(m.color) + "\"")) + "]");
                sb.Append("}");
            }
            sb.Append("],\"meshes\":" + meshes.Count + "}\n");
            File.WriteAllText(Path.Combine(outFolder, "check.json"), sb.ToString());

            Shot(go, Path.Combine(outFolder, "as-exported.png"));
            Pose(go, "arm", Quaternion.Euler(60, 0, 0), Vector3.zero);
            Pose(go, "elevator", Quaternion.identity, new Vector3(0, 0.5588f, 0));
            Pose(go, "climber", Quaternion.Euler(90, 0, 0), Vector3.zero);
            Shot(go, Path.Combine(outFolder, "moved.png"));
            UnityEngine.Object.DestroyImmediate(go);
        }

        [Serializable] class Sheet { public Mechanism[] mechanisms; }
        [Serializable] class Mechanism { public string name; public string motion; public string axis; public string parent; public float[] limits; }

        class Driven { public Mechanism m; public Transform t; public ConfigurableJoint joint; public float target; public Vector3 axis; }

        // The setup MoSim's "Generic Joints" page describes: a Rigidbody and a ConfigurableJoint on the object, connected to what
        // it rides on, every axis locked but one. The position is read from the object's own localPosition or localRotation.
        static void Joints(string model, string outFolder)
        {
            var sheet = JsonUtility.FromJson<Sheet>(File.ReadAllText(Path.Combine(Path.GetDirectoryName(model), "mechanisms.json")));
            var root = UnityEngine.Object.Instantiate(AssetDatabase.LoadAssetAtPath<GameObject>(model));
            root.AddComponent<Rigidbody>().isKinematic = true;
            var bodies = new Dictionary<string, Rigidbody> { ["Drive"] = root.GetComponent<Rigidbody>() };
            var driven = new List<Driven>();
            foreach (var m in sheet.mechanisms)
            {
                var t = root.GetComponentsInChildren<Transform>(true).First(x => x.name == m.name && x.parent.name == m.name + "_pivot");
                var body = t.gameObject.AddComponent<Rigidbody>();
                body.useGravity = false;
                body.mass = 5;
                body.automaticCenterOfMass = false;
                body.automaticInertiaTensor = false;
                body.inertiaTensor = Vector3.one * 0.5f;
                var joint = t.gameObject.AddComponent<ConfigurableJoint>();
                joint.connectedBody = bodies[m.parent];
                joint.xMotion = joint.yMotion = joint.zMotion = ConfigurableJointMotion.Locked;
                joint.angularXMotion = joint.angularYMotion = joint.angularZMotion = ConfigurableJointMotion.Locked;
                var drive = new JointDrive { positionDamper = 1e5f, maximumForce = float.MaxValue };
                bool slides = m.motion == "slides";
                if (slides) { joint.yMotion = ConfigurableJointMotion.Free; joint.yDrive = drive; }
                else if (m.axis == "Y") { joint.angularYMotion = ConfigurableJointMotion.Free; joint.angularYZDrive = drive; }
                else { joint.angularXMotion = ConfigurableJointMotion.Free; joint.angularXDrive = drive; }
                float target = slides ? 6 : 45; // inches or degrees
                if (m.limits != null && m.limits.Length == 2) target = m.limits[1] * (slides ? 0.9f : 0.4f);
                bodies[m.name] = body;
                driven.Add(new Driven { m = m, t = t, joint = joint, target = target, axis = m.axis == "X" ? Vector3.right : Vector3.up });
            }

            float Now(Driven d)
            {
                if (d.m.motion == "slides") return d.t.localPosition.y / 0.0254f;
                d.t.localRotation.ToAngleAxis(out float angle, out Vector3 axis);
                return Mathf.DeltaAngle(0, angle * Vector3.Dot(axis, d.axis));
            }

            var mode = Physics.simulationMode; // Unity saves this in the project's settings, so put it back after
            Physics.simulationMode = SimulationMode.Script;
            Physics.SyncTransforms();
            for (int step = 0; step < 400; step++)
            {
                foreach (var d in driven)
                {
                    float error = d.target - Now(d);
                    if (d.m.motion == "slides") d.joint.targetVelocity = Vector3.up * (-error * 0.0254f * 3);
                    else d.joint.targetAngularVelocity = d.axis * (error * Mathf.Deg2Rad * 3);
                }
                Physics.Simulate(0.02f);
            }
            Physics.simulationMode = mode;
            var lines = new StringBuilder();
            foreach (var d in driven)
            {
                bool slides = d.m.motion == "slides";
                float drift = slides ? new Vector2(d.t.localPosition.x, d.t.localPosition.z).magnitude : d.t.localPosition.magnitude;
                float twist = slides ? Quaternion.Angle(Quaternion.identity, d.t.localRotation)
                                     : Vector3.Angle(d.t.localRotation * d.axis, d.axis);
                float now = Now(d);
                bool ok = Mathf.Abs(now - d.target) < (slides ? 0.1f : 0.5f) && drift < 0.002f && twist < 0.5f;
                lines.AppendLine(string.Format(CultureInfo.InvariantCulture, "{0} {1}: target {2:F1}, reached {3:F2} {4}; off its axis by {5:F2} mm, {6:F2} deg",
                    ok ? "OK  " : "FAIL", d.m.name, d.target, now, slides ? "in" : "deg", drift * 1000, twist));
            }
            File.WriteAllText(Path.Combine(outFolder, "joints.txt"), lines.ToString());
            Shot(root, Path.Combine(outFolder, "joints.png"));
            UnityEngine.Object.DestroyImmediate(root);
        }

        static void Pose(GameObject root, string name, Quaternion turn, Vector3 move)
        {
            var t = root.GetComponentsInChildren<Transform>(true).FirstOrDefault(x => x.name == name);
            if (t == null) return;
            t.localRotation = turn;
            t.localPosition = move;
        }

        static void Shot(GameObject go, string path)
        {
            var b = new Bounds(go.transform.position + Vector3.up * 0.5f, Vector3.one);
            foreach (var r in go.GetComponentsInChildren<Renderer>()) b.Encapsulate(r.bounds);
            var cam = new GameObject("cam").AddComponent<Camera>();
            var sun = new GameObject("sun").AddComponent<Light>();
            sun.type = LightType.Directional;
            sun.transform.rotation = Quaternion.Euler(45, 200, 0);
            RenderSettings.ambientMode = AmbientMode.Flat;
            RenderSettings.ambientLight = Color.gray;
            cam.clearFlags = CameraClearFlags.SolidColor;
            cam.backgroundColor = new Color(0.93f, 0.94f, 0.96f);
            cam.transform.position = b.center + new Vector3(1f, 0.55f, 1f).normalized * b.extents.magnitude * 3.2f;
            cam.transform.LookAt(b.center);
            cam.fieldOfView = 36;
            var rt = new RenderTexture(1200, 900, 24);
            cam.targetTexture = rt;
            cam.Render();
            RenderTexture.active = rt;
            var tex = new Texture2D(1200, 900, TextureFormat.RGB24, false);
            tex.ReadPixels(new Rect(0, 0, 1200, 900), 0, 0);
            File.WriteAllBytes(path, tex.EncodeToPNG());
            RenderTexture.active = null;
            UnityEngine.Object.DestroyImmediate(cam.gameObject);
            UnityEngine.Object.DestroyImmediate(sun.gameObject);
        }
    }
}
